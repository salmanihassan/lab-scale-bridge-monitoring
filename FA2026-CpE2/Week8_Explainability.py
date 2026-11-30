"""
Week8_Explainability.py
Fall CpE-2: Anomaly Detection for CC3220SF Vibration Test Rig — Week 8
Dimitri Cromarty | Howard University CEA | Design for Dependability Lab

Explanations for the locked Week 7 detection stack (window-mean residual z-rule on temperature and
humidity) and for the ME-2 digital twin channels.

    condition_table     readable label and observed offset for each attack condition
    splice              clean packets followed by attacked copies of the same positions
    explain_window      plain-language sentence for one window decision
    breakdown           per-sensor anomaly breakdown: detection rate and whether the larger z is on
                        the attacked sensor, by condition, window length and tier
    perm_importance     permutation importance of the Week 6 MLP inputs (drop in AUC)
    ae_feature_error    per-feature reconstruction error of the Week 5 autoencoder
    plot_*              the four explainability figures

Everything uses the same seq-range test split as Weeks 5-7, so no value in these tables was used
to fit or tune a model or a threshold.
"""

import json
import numpy as np
import pandas as pd
import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from sklearn.metrics import roc_auc_score

from Week5_UnsupervisedModels import window_features
from Week6_NeuralModels import TwinBaseline, residual_windows, make_xy, FEATS
from Week7_DetectionStack import WindowZStack, CHANNELS

FAMILY = {"A1.1": "constant offset", "A1.2": "gain error", "A1.3": "calibration shift"}
ATTACKED = {"temperature_c": "temp_c", "humidity": "humidity"}
SENSOR_NAME = {"temp_c": "temperature", "humidity": "humidity"}
UNIT = {"temp_c": "°C", "humidity": "%RH"}

# Plot style: validated categorical slots 1 and 2 (blue, orange), recessive neutrals, light surface.
INK, INK2, GRID, SURFACE = "#0b0b0b", "#52514e", "#dcdbd5", "#fcfcfb"
C_TEMP, C_HUM, C_AUX = "#2a78d6", "#eb6834", "#1baf7a"
SEQ_BLUE = ["#eaf1fb", "#cfe0f6", "#a8c8ee", "#6fa4e0", "#2a78d6", "#1d5aa3"]


def _style(ax):
    ax.set_facecolor(SURFACE)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(GRID)
    ax.tick_params(colors=INK2, labelsize=8)
    ax.grid(axis="y", color=GRID, lw=0.6)
    ax.set_axisbelow(True)


# ------------------------------------------------------------------ conditions and streams

def condition_table(df):
    """One row per (family, channel, severity): observed mean offset of the attacked sensor."""
    a = df[df.is_attack].copy()
    a["d_temp"] = a.temp_c - a.base_temp
    a["d_hum"] = a.humidity - a.base_hum
    rows = []
    for (fam, ch, sev), g in a.groupby(["family", "channel", "severity"]):
        sensor = ATTACKED[ch]
        off = float(g.d_temp.mean() if sensor == "temp_c" else g.d_hum.mean())
        rows.append({"family": fam, "channel": ch, "severity": sev, "sensor": sensor, "offset": round(off, 2),
                     "label": f"{FAMILY[fam]}, {SENSOR_NAME[sensor]} {off:+.1f} {UNIT[sensor]}"})
    return pd.DataFrame(rows)


def splice(splits, key, onset=60):
    """Clean test packets up to `onset`, then the attacked copies of the same positions."""
    clean, att = splits["clean"]["test"], splits["attacks"][key]["test"]
    n = min(len(clean), len(att))
    s = pd.concat([clean.iloc[:onset], att.iloc[onset:n]])[["temp_c", "humidity"]].reset_index(drop=True)
    s["attacked"] = np.arange(len(s)) >= onset
    return s


def packet_residuals(stack, packets):
    """(measured - expected) / tolerance for every packet, in tolerance units."""
    return (packets[CHANNELS] - stack.mu) / stack.sd


def first_flag(z, thr):
    """Index (window end) of the first window above the threshold, or None."""
    hit = z[z.z_max > thr]
    return int(hit.end.iloc[0]) if len(hit) else None


# ------------------------------------------------------------------ explanations

def explain_window(row, W, stack, interval_ms=257.2):
    """One plain-language sentence for a window decision. `row` needs mean_t, mean_h, z_temp, z_hum."""
    adv, alm = stack.threshold(W, "advisory"), stack.threshold(W, "alarm")
    zmax = max(abs(row["z_temp"]), abs(row["z_hum"]))
    tier = "ALARM" if zmax > alm else "ADVISORY" if zmax > adv else "NORMAL"
    parts = []
    for sensor, z, mean in (("temp_c", row["z_temp"], row["mean_t"]), ("humidity", row["z_hum"], row["mean_h"])):
        z = 0.0 if abs(z) < 0.05 else z
        parts.append(f"{SENSOR_NAME[sensor]} averaged {mean:.2f} {UNIT[sensor]} against an expected "
                     f"{stack.mu[sensor]:.2f} (normal scatter {stack.sd[sensor]:.2f}), which is {z:+.1f} sigma")
    driver = "temp_c" if abs(row["z_temp"]) >= abs(row["z_hum"]) else "humidity"
    seconds = W * interval_ms / 1000
    msg = (f"{tier} (last {W} packets, about {seconds:.0f} s): " + "; ".join(parts) + ". ")
    if tier == "NORMAL":
        msg += "Both sensors are inside their normal range."
    else:
        msg += (f"The {SENSOR_NAME[driver]} sensor drives the flag; the threshold for {tier.lower()} is "
                f"{alm if tier == 'ALARM' else adv:.1f} sigma.")
    return msg


# ------------------------------------------------------------------ per-sensor breakdown

def breakdown(splits, stack, conds):
    """Detection rate over test windows of every attack condition, and how often the larger z is on
    the attacked sensor ('driver correct'), by window length and tier."""
    rows = []
    for key, parts in splits["attacks"].items():
        att = parts["test"]
        sensor = ATTACKED[key[1]]
        col, other = ("z_temp", "z_hum") if sensor == "temp_c" else ("z_hum", "z_temp")
        for W in stack.windows:
            z = stack.window_z(att, W)
            correct = z[col].abs() >= z[other].abs()
            for tier in ("advisory", "alarm"):
                flagged = z.z_max > stack.threshold(W, tier)
                rows.append({"family": key[0], "channel": key[1], "severity": key[2], "sensor": sensor, "W": W,
                             "tier": tier, "windows": len(z), "detected": float(flagged.mean()),
                             "driver_correct": float(correct[flagged].mean()) if flagged.any() else np.nan,
                             "median_abs_z_attacked": float(z[col].abs().median()),
                             "median_abs_z_other": float(z[other].abs().median())})
    out = pd.DataFrame(rows).merge(conds[["family", "channel", "severity", "label", "offset"]],
                                   on=["family", "channel", "severity"])
    return out


def clean_false_alarms(splits, stack):
    rows = []
    clean = splits["clean"]["test"]
    for W in stack.windows:
        z = stack.window_z(clean, W)
        for tier in ("advisory", "alarm"):
            rows.append({"W": W, "tier": tier, "windows": len(z), "flagged": int((z.z_max > stack.threshold(W, tier)).sum())})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ feature importance

def _twin_from_model(m):
    tw = TwinBaseline()
    tw.mu = pd.Series(m["twin"]["expected"])
    tw.sd = pd.Series(m["twin"]["tolerance"])
    return tw


def perm_importance(model_path, splits, n_repeats=30, seed=0):
    """Drop in AUC when one MLP input column is shuffled, on test windows of every attack condition."""
    m = joblib.load(model_path)
    W, tw = m["window"], _twin_from_model(m)
    keys = list(splits["attacks"].keys())
    X, y, _ = make_xy(lambda p: residual_windows(tw, p, W), splits, "test", keys)
    score = lambda A: m["mlp"].predict_proba(m["scaler"].transform(A))[:, 1]
    base = roc_auc_score(y, score(X))
    rng = np.random.default_rng(seed)
    rows = []
    for j, name in enumerate(m["features"]):
        drops = []
        for _ in range(n_repeats):
            Xp = X.copy()
            Xp[:, j] = rng.permutation(Xp[:, j])
            drops.append(base - roc_auc_score(y, score(Xp)))
        rows.append({"W": W, "feature": name, "auc_drop": float(np.mean(drops)), "auc_drop_sd": float(np.std(drops)), "base_auc": base})
    return pd.DataFrame(rows)


def ae_feature_error(model_path, splits):
    """Mean squared reconstruction error per window feature for clean windows and for each attacked sensor."""
    m = joblib.load(model_path)
    sc, W = m["scorer"], m["window"]

    def err(packets):
        f = window_features(packets.temp_c, packets.humidity, W)
        Xs = sc.scaler.transform(f[FEATS].values)
        return ((Xs - sc.model.predict(Xs)) ** 2)

    rows = [{"W": W, "windows_of": "clean", **dict(zip(FEATS, err(splits["clean"]["test"]).mean(axis=0)))}]
    for sensor, label in (("temp_c", "temperature attacks"), ("humidity", "humidity attacks")):
        E = np.vstack([err(parts["test"]) for key, parts in splits["attacks"].items() if ATTACKED[key[1]] == sensor])
        rows.append({"W": W, "windows_of": label, **dict(zip(FEATS, E.mean(axis=0)))})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ figures

def plot_residuals(stack, splits, conds, path, interval_ms=257.2):
    cases = [(("A1.1", "temperature_c", "S3"), "Detected: temperature offset"),
             (("A1.1", "humidity", "S2"), "Detected: humidity offset"),
             (("A1.1", "temperature_c", "S1"), "Not detected: smallest offset")]
    W = 50
    adv, alm = stack.threshold(W, "advisory"), stack.threshold(W, "alarm")
    onset = 60
    fig, axes = plt.subplots(len(cases), 2, figsize=(10.2, 7.6), facecolor=SURFACE)
    for r, (key, title) in enumerate(cases):
        s = splice(splits, key, onset)
        res = packet_residuals(stack, s)
        z = stack.window_z(s, W)
        lab = conds[(conds.family == key[0]) & (conds.channel == key[1]) & (conds.severity == key[2])].label.iloc[0]
        a1, a2 = axes[r]
        for ax in (a1, a2):
            _style(ax)
            ax.axvline(onset, color=INK2, ls=":", lw=1)
        # left: per-packet residuals
        a1.axhspan(-3, 3, color=GRID, alpha=0.5, lw=0)
        a1.plot(res.index, res.temp_c, color=C_TEMP, lw=1.0)
        a1.plot(res.index, res.humidity, color=C_HUM, lw=1.0)
        a1.set_ylim(-7, 7)
        a1.set_title(f"{title}\n{lab}", fontsize=9, color=INK, loc="left")
        a1.set_ylabel("one packet, in tolerance units", fontsize=8, color=INK2)
        a1.text(onset + 1, 6.2, "attack starts", fontsize=8, color=INK2)
        a1.text(1, 4.1, "inside this band: normal scatter", fontsize=7.5, color=INK2)
        a1.text(res.index.max(), res.temp_c.iloc[-12:].mean(), "  temperature", color=C_TEMP, fontsize=8, va="center")
        a1.text(res.index.max(), res.humidity.iloc[-12:].mean() + (0.8 if r == 0 else 0), "  humidity", color=C_HUM, fontsize=8, va="center")
        # right: window z
        a2.plot(z.end, z.z_temp, color=C_TEMP, lw=1.4)
        a2.plot(z.end, z.z_hum, color=C_HUM, lw=1.4)
        for thr, name in ((adv, "advisory"), (alm, "alarm")):
            for sgn in (1, -1):
                a2.axhline(sgn * thr, color=INK2, ls="--" if name == "advisory" else "-", lw=0.9)
            a2.text(z.end.max(), thr + 0.3 if name == "alarm" else thr - 0.3, f"{name} {thr:.1f}", fontsize=7.5, color=INK2,
                    ha="right", va="bottom" if name == "alarm" else "top")
        ymax = max(8, float(np.nanmax(np.abs(z[["z_temp", "z_hum"]].values))) + 1)
        a2.set_ylim(-ymax, ymax)
        a2.set_ylabel(f"mean of last {W}, in sigma", fontsize=8, color=INK2)
        ff = first_flag(z, adv)
        if ff is not None:
            a2.axvline(ff, color=INK, lw=0.8)
            a2.text(ff + 1, -ymax + 1.0, f"advisory at packet {ff}\n({(ff - onset) * interval_ms / 1000:.0f} s after start)",
                    fontsize=8, color=INK)
        else:
            a2.text(onset + 2, ymax - 2.0, "never crosses a threshold:\nwindow mean stays inside normal scatter", fontsize=8, color=INK)
        if r == len(cases) - 1:
            a1.set_xlabel("packet", fontsize=8, color=INK2)
            a2.set_xlabel("packet (end of window)", fontsize=8, color=INK2)
    fig.text(0.01, 0.995, "How the detector sees an attack: packet residuals (left) and the window statistic it thresholds (right)",
             fontsize=10.5, color=INK, va="top", weight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.965))
    fig.savefig(path, dpi=200, facecolor=SURFACE)
    plt.close(fig)


def plot_breakdown(bd, path):
    order = [("temperature_c", "A1.1"), ("temperature_c", "A1.2"), ("temperature_c", "A1.3"), ("humidity", "A1.1"), ("humidity", "A1.2")]
    rows = []
    for ch, fam in order:
        for sev in ("S1", "S2", "S3"):
            g = bd[(bd.channel == ch) & (bd.family == fam) & (bd.severity == sev)]
            if g.empty:
                continue
            get = lambda W, t: float(g[(g.W == W) & (g.tier == t)].detected.iloc[0])
            drv = g[(g.W == 50) & (g.tier == "advisory")].driver_correct.iloc[0]
            rows.append((g.label.iloc[0], [get(10, "advisory"), get(10, "alarm"), get(50, "advisory"), get(50, "alarm"), drv]))
    labels = [r[0] for r in rows]
    M = np.array([r[1] for r in rows])
    cols = ["10 packets\nadvisory", "10 packets\nalarm", "50 packets\nadvisory", "50 packets\nalarm", "flag points at\nthe right sensor"]
    from matplotlib.colors import ListedColormap, BoundaryNorm
    cmap = ListedColormap(SEQ_BLUE)
    norm = BoundaryNorm([0, 0.01, 0.25, 0.5, 0.75, 0.99, 1.01], cmap.N)
    fig, ax = plt.subplots(figsize=(9.2, 6.4), facecolor=SURFACE)
    Mp = np.where(np.isnan(M), 0, M)
    ax.imshow(Mp, cmap=cmap, norm=norm, aspect="auto")
    for i in range(M.shape[0]):
        for j in range(M.shape[1]):
            v = M[i, j]
            txt = "-" if np.isnan(v) else f"{100 * v:.0f}%"
            dark = (not np.isnan(v)) and v >= 0.5
            ax.text(j, i, txt, ha="center", va="center", fontsize=8.5, color="white" if dark else INK)
    ax.set_xticks(range(len(cols)))
    ax.set_xticklabels(cols, fontsize=8, color=INK2)
    ax.xaxis.tick_top()
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(labels, fontsize=8.5, color=INK)
    ax.set_xticks(np.arange(-.5, M.shape[1], 1), minor=True)
    ax.set_yticks(np.arange(-.5, M.shape[0], 1), minor=True)
    ax.grid(which="minor", color=SURFACE, lw=2)
    ax.tick_params(which="both", length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.axvline(3.5, color=SURFACE, lw=6)
    ax.set_title("Share of test windows flagged, by attacked sensor and condition\n(\"-\" = nothing was flagged, so there is nothing to attribute)",
                 fontsize=10, color=INK, loc="left", pad=34)
    fig.tight_layout()
    fig.savefig(path, dpi=200, facecolor=SURFACE)
    plt.close(fig)


def plot_importance(perm, ae, bd, path):
    fig, axes = plt.subplots(1, 3, figsize=(11.4, 3.9), facecolor=SURFACE)
    names = {"mean_t": "mean\ntemp", "mean_h": "mean\nhumidity", "std_t": "spread\ntemp", "std_h": "spread\nhumidity"}
    # (a) MLP permutation importance
    ax = axes[0]; _style(ax)
    x = np.arange(len(FEATS)); w = 0.38
    for k, (W, c) in enumerate(((10, C_TEMP), (50, C_HUM))):
        g = perm[perm.W == W].set_index("feature").loc[FEATS]
        ax.bar(x + (k - 0.5) * w, g.auc_drop, w - 0.04, yerr=g.auc_drop_sd, color=c, error_kw={"lw": 0.8, "ecolor": INK2},
               label=f"{W}-packet window")
    ax.set_xticks(x); ax.set_xticklabels([names[f] for f in FEATS], fontsize=8)
    ax.set_title("(a) Neural net: what it relies on\n(AUC lost when an input is shuffled)", fontsize=9, color=INK, loc="left")
    ax.legend(frameon=False, fontsize=8, loc="upper right")
    # (b) autoencoder per-feature reconstruction error
    ax = axes[1]; _style(ax)
    sets = [("clean", INK2), ("temperature attacks", C_TEMP), ("humidity attacks", C_HUM)]
    w = 0.27
    for k, (lab, c) in enumerate(sets):
        r = ae[ae.windows_of == lab].iloc[0]
        ax.bar(x + (k - 1) * w, [r[f] for f in FEATS], w - 0.03, color=c, label=lab)
    ax.set_yscale("log")
    ax.set_xticks(x); ax.set_xticklabels([names[f] for f in FEATS], fontsize=8)
    ax.set_title("(b) Autoencoder: where it cannot\nreconstruct (50-packet windows)", fontsize=9, color=INK, loc="left")
    ax.legend(frameon=False, fontsize=7.5, loc="upper left")
    # (c) window z: which sensor moves
    ax = axes[2]; _style(ax)
    g = bd[(bd.W == 50) & (bd.tier == "advisory")]
    cats = [("temp_c", "temperature\nattacks"), ("humidity", "humidity\nattacks")]
    x2 = np.arange(len(cats)); w = 0.36
    ax.bar(x2 - w / 2, [g[g.sensor == s].median_abs_z_attacked.median() for s, _ in cats], w - 0.04, color=C_TEMP, label="attacked sensor")
    ax.bar(x2 + w / 2, [g[g.sensor == s].median_abs_z_other.median() for s, _ in cats], w - 0.04, color=INK2, label="the other sensor")
    ax.axhline(stack_thr(bd, 50), color=INK, lw=0.9, ls="--")
    ax.text(-0.45, stack_thr(bd, 50) + 0.3, "advisory threshold", fontsize=7.5, color=INK, ha="left")
    ax.set_xticks(x2); ax.set_xticklabels([c for _, c in cats], fontsize=8)
    ax.set_title("(c) Window rule: which sensor moves\n(median |z| over all conditions, 50 packets)", fontsize=9, color=INK, loc="left")
    ax.legend(frameon=False, fontsize=8, loc="upper left")
    fig.tight_layout()
    fig.savefig(path, dpi=200, facecolor=SURFACE)
    plt.close(fig)


_THR = {}


def stack_thr(bd, W):
    return _THR.get(W, 4.64)


def set_thresholds(stack):
    for W in stack.windows:
        _THR[W] = stack.threshold(W, "advisory")


def plot_twin_sensors(frame, path, lim=25):
    """Per-sensor z of the ME-2 twin by run group. frame: role, strain_left_z, strain_right_z, accel_z_plot.
    Points beyond +/-lim are drawn as triangles at the edge of the axis."""
    groups = [("fit", "Runs the twin\nwas built from"), ("setup_check", "9/11 session\n(different setup)"),
              ("event", "10/9 wind and\nimpact runs")]
    sensors = [("strain_left_z", "Left load cell"), ("strain_right_z", "Right load cell"), ("accel_z_plot", "Acceleration")]
    fig, axes = plt.subplots(1, 3, figsize=(11.2, 4.2), facecolor=SURFACE, sharex=True)
    rng = np.random.default_rng(1)
    for ax, (col, title) in zip(axes, sensors):
        _style(ax)
        ax.axhspan(-3, 3, color=GRID, alpha=0.55, lw=0)
        for i, (role, _) in enumerate(groups):
            v = frame[frame.role == role][col].dropna().values
            x = i + rng.uniform(-0.22, 0.22, len(v))
            inside = np.abs(v) <= lim
            ax.scatter(x[inside], v[inside], s=14, color=C_TEMP, alpha=0.75, edgecolor="none", zorder=3)
            for sign, mk in ((1, "^"), (-1, "v")):
                off = (~inside) & (np.sign(v) == sign)
                if off.any():
                    ax.scatter(x[off], np.full(off.sum(), sign * (lim - 1.5)), s=26, marker=mk, color=C_HUM, zorder=4)
                    ax.text(i + 0.3, sign * (lim - 1.5), f"{off.sum()} off scale", fontsize=7.5, color=INK2, va="center")
        ax.set_ylim(-lim, lim)
        ax.set_xticks(range(len(groups)))
        ax.set_xticklabels([g[1] for g in groups], fontsize=8)
        ax.set_title(title, fontsize=9.5, color=INK, loc="left")
    axes[0].set_ylabel("distance from twin, in tolerances (z)", fontsize=8, color=INK2)
    axes[0].text(-0.42, 4.0, "normal band: +/-3", fontsize=7.5, color=INK2)
    fig.suptitle("Which sensor disagrees with the ME-2 twin, by group of runs", x=0.01, ha="left", fontsize=10.5, color=INK, weight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(path, dpi=200, facecolor=SURFACE)
    plt.close(fig)
