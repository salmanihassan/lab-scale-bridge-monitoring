#!/usr/bin/env python3
"""
report_analysis.py: the results in the CpE-2 final report that are not produced by a weekly script.

    python report_analysis.py --research <folder holding the Week scripts> --out <output folder>

1. Twin held-out accuracy   fit the load-cell twin on one ME-2 day, score it on the other day (0.5 and 1.0 kg exist on both).
2. Temperature correction   six 10/9 no-load runs (never used to fit the twin), right load cell with and without the correction.
3. Live board run           the 2 November 2026 session logs: honest-traffic false alarms, and for each attack button the
                            first packet at which the intended detection layer fired.
Writes CSVs to <out>/results and figures to <out>/figures. Deterministic: no random numbers.
"""
import argparse
import json
import math
import os
import sys
import warnings

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

p = argparse.ArgumentParser()
p.add_argument("--research", required=True)
p.add_argument("--out", required=True)
args = p.parse_args()
research, out = os.path.abspath(args.research), os.path.abspath(args.out)
res, fig = os.path.join(out, "results"), os.path.join(out, "figures")
os.makedirs(res, exist_ok=True)
os.makedirs(fig, exist_ok=True)
sys.path.insert(0, research)
os.chdir(research)

from Week3_FeatureExtractor import (ACCEL_COL, CELLS, DigitalTwinV2, fit_runs, load_redo_runs,  # noqa: E402
                                    thermal_coefficients)

BLUE, ORANGE, GREY = "#2563a8", "#d97a2b", "#7a7f87"
plt.rcParams.update({"font.size": 9, "axes.grid": True, "grid.alpha": 0.25, "figure.dpi": 150})
summary = {}

# --------------------------------------------------------------------------------------------- 1. held-out day
runs = load_redo_runs()
fit = fit_runs(runs)
fit = fit.assign(day=np.where(fit.session.str.startswith("918"), "9/18", "9/25"))
published = DigitalTwinV2(fit.drop(columns="day"))
rows = []
for train_day, test_day in (("9/18", "9/25"), ("9/25", "9/18")):
    train, test = fit[fit.day == train_day], fit[fit.day == test_day]
    twin = DigitalTwinV2(train.drop(columns="day"))
    trained = {(r.position_code, r.load_kg) for r in train.itertuples()}
    for _, r in test[test.load_kg > 0].iterrows():
        if (r.position_code, r.load_kg) not in trained:
            continue                                   # level not measured on the training day: not scored
        exp = twin.expected(r.load_kg, r.position_code, r.vibration_pwm)
        for cell, col in CELLS.items():
            rows.append({"train_day": train_day, "test_day": test_day, "test_id": r.test_id, "position": r.position_code,
                         "load_kg": r.load_kg, "cell": cell, "measured": r[col], "predicted": exp[cell]})
held = pd.DataFrame(rows)
held["error"] = held.measured - held.predicted
held["abs_pct"] = (held.error.abs() / held.measured.abs()) * 100
held["within_2tol"] = held.error.abs() <= 2 * held.cell.map(published.tolerance)
held.to_csv(os.path.join(res, "twin_heldout_runs.csv"), index=False)
met = held.groupby(["train_day", "test_day", "cell"]).agg(
    n=("error", "size"), mae=("error", lambda e: e.abs().mean()), rmse=("error", lambda e: math.sqrt((e ** 2).mean())),
    bias=("error", "mean"), median_abs_pct=("abs_pct", "median"), within_2tol=("within_2tol", "mean")).reset_index()
met.to_csv(os.path.join(res, "twin_heldout_metrics.csv"), index=False)
ins = []
res_in = published.residual_frame(fit.drop(columns="day"))
for cell in CELLS:
    e = res_in[f"strain_{cell}_residual"]
    ins.append({"cell": cell, "n": len(e), "mae": e.abs().mean(), "rmse": math.sqrt((e ** 2).mean())})
e = res_in.accel_residual
ins.append({"cell": "accel", "n": len(e), "mae": e.abs().mean(), "rmse": math.sqrt((e ** 2).mean())})
pd.DataFrame(ins).to_csv(os.path.join(res, "twin_insample_metrics.csv"), index=False)

f, axes = plt.subplots(1, 2, figsize=(7.2, 3.3))
for ax, cell in zip(axes, ("left", "right")):
    for (tr, te), g in held[held.cell == cell].groupby(["train_day", "test_day"]):
        ax.scatter(g.predicted / 1e3, g.measured / 1e3, s=18, color=BLUE if tr == "9/18" else ORANGE,
                   marker="o" if tr == "9/18" else "^", label=f"fit {tr}, test {te}", alpha=0.8)
    lim = [0, held[held.cell == cell][["measured", "predicted"]].max().max() / 1e3 * 1.05]
    ax.plot(lim, lim, color=GREY, lw=1, ls="--")
    ax.set_xlabel("predicted (thousand counts)")
    ax.set_ylabel("measured (thousand counts)")
    ax.set_title(f"{cell.capitalize()} load cell")
    ax.legend(fontsize=7)
f.tight_layout()
f.savefig(os.path.join(fig, "report_twin_heldout.png"))
plt.close(f)

# --------------------------------------------------------------------------------------------- 2. temperature correction
k = float(thermal_coefficients().slope_right.mean())
plain = DigitalTwinV2(fit.drop(columns="day"))
corr = DigitalTwinV2(fit.drop(columns="day"), temp_coef={"right": k})
ev = load_redo_runs(include_events=True)
ev = ev[ev.session.str.startswith("10_9")]
rows = []
for _, r in ev.iterrows():
    temp = {"right": r.temp_right_mean_C}
    for name, tw in (("without", plain), ("with", corr)):
        exp = tw.expected(r.load_kg, r.position_code, r.vibration_pwm, temp)["right"]
        rows.append({"test_id": r.test_id, "condition": r.test_condition, "temp_right_C": r.temp_right_mean_C,
                     "correction": name, "measured": r[CELLS["right"]], "expected": exp,
                     "residual": r[CELLS["right"]] - exp, "z": (r[CELLS["right"]] - exp) / published.tolerance["right"]})
tc = pd.DataFrame(rows)
tc.to_csv(os.path.join(res, "twin_temperature_correction.csv"), index=False)
f, ax = plt.subplots(figsize=(7.2, 2.9))
ids = list(dict.fromkeys(tc.test_id))
x = np.arange(len(ids))
for i, (name, col) in enumerate((("without", GREY), ("with", BLUE))):
    ax.bar(x + (i - 0.5) * 0.38, tc[tc.correction == name].set_index("test_id").loc[ids].z, 0.38, color=col,
           label=f"{name} temperature correction")
for y in (2, -2):
    ax.axhline(y, color=ORANGE, lw=1, ls="--")
ax.set_xticks(x, ids)
ax.set_ylabel("right-cell error (tolerances)")
ax.legend(fontsize=7)
f.tight_layout()
f.savefig(os.path.join(fig, "report_temperature_correction.png"))
plt.close(f)
summary["temp_coef_right_counts_per_C"] = k
summary["thermal_runs"] = thermal_coefficients()[["run", "samples", "slope_right", "corr_right", "temp_range_right"]].to_dict("records")

# --------------------------------------------------------------------------------------------- 3. live board run
logs = os.path.join(research, "demo_live", "logs")
d = pd.read_csv(os.path.join(logs, "session_20261102_122316.csv"))
first = pd.read_csv(os.path.join(logs, "session_20261102_104717.csv"))
first = first.iloc[:int(np.argmax(first.relay.values != "pass"))]
d["layers"] = d.layers.fillna("")

# signature failures across every 2 November board session, by relay mode
sig = []
for name in sorted(os.listdir(logs)):
    if name.startswith("session_20261102_") and name.endswith(".csv"):
        try:
            s = pd.read_csv(os.path.join(logs, name))
        except pd.errors.EmptyDataError:
            continue
        bad = s.integrity != "HMAC valid"
        sig.append({"file": name, "rows": len(s), "signature_failures": int(bad.sum()),
                    "failures_while_pass": int((bad & (s.relay == "pass")).sum())})
sig = pd.DataFrame(sig)
sig.to_csv(os.path.join(res, "live_signature_failures.csv"), index=False)

# honest window: after the zero had taken effect (12:29) and before the first attack button (12:46)
h = d[(d.host_time >= "12:29") & (d.host_time < "12:46") & (d.relay == "pass")]
fa = []
for col, label in (("z_left", "Load cell L"), ("z_right", "Load cell R"), ("z_accel", "Accelerometer"), ("z_temp", "Temperature")):
    z = h[col].reset_index(drop=True)
    wz = z.rolling(10).mean() * math.sqrt(10)
    fa.append({"channel": label, "packets": len(z), "single_packet_over_3.2": int((z.abs() > 3.2).sum()),
               "window_over_4.6": int((wz.abs() > 4.6).sum()), "median_z": round(float(z.median()), 3),
               "p99_abs_z": round(float(z.abs().quantile(0.99)), 2)})
pd.DataFrame(fa).to_csv(os.path.join(res, "live_honest_by_channel.csv"), index=False)
summary["honest_window"] = {"packets": len(h), "hmac_valid": int((h.integrity == "HMAC valid").sum()),
                            "accepted": int((h.fresh == "ACCEPTED").sum()), "rows_with_any_alert": int(h.alert.notna().sum()),
                            "twin_layer_rows": int(h.layers.str.contains("Digital twin").sum()),
                            "baseline_layer_rows": int(h.layers.str.contains("Baseline check").sum()),
                            "arrival_layer_rows": int(h.layers.str.contains("Arrival").sum()),
                            "temp_start_C": float(h.temp_c.iloc[:30].median()), "temp_end_C": float(h.temp_c.iloc[-30:].median())}
iv = pd.to_datetime(first.host_time, format="%H:%M:%S.%f").diff().dt.total_seconds().dropna()
summary["first_contact"] = {"packets": len(first), "normal": int((first.status == "normal").sum()),
                            "rows_with_any_alert": int(first.alert.notna().sum()),
                            "missing_sequence_numbers": int(first.seq.iloc[-1] - first.seq.iloc[0] + 1 - len(first)),
                            "interval_median_s": float(iv.median()), "interval_p95_s": float(iv.quantile(0.95)),
                            "interval_max_s": float(iv.max())}

INTENDED = {"offset": "Digital twin residual", "scale": "Digital twin residual", "freeze": "Load-freeze detector",
            "replay": "Receiver freshness", "drop": "Receiver freshness (sequence gaps)", "tamper": "Encryption / tag",
            "freshreplay": "Payload history", "delay": "Arrival timing", "burst": "Arrival timing", "fault": "Sensor-fault check"}
seg_id = (d.relay != d.relay.shift()).cumsum()
segs = []
for _, g in d.groupby(seg_id):
    m = g.relay.iloc[0]
    if m == "pass":
        continue
    layer = INTENDED[m]
    hit = g.layers.apply(lambda s: layer in [x.strip() for x in s.split(";")]).values
    prev = d.iloc[max(0, g.index[0] - 60):g.index[0]]
    prev_pass = prev[prev.relay == "pass"]
    segs.append({"start": g.host_time.iloc[0][:8], "mode": m, "packets": len(g), "intended_layer": layer,
                 "packets_flagged_by_layer": int(hit.sum()), "first_flag_packet": int(np.argmax(hit) + 1) if hit.any() else None,
                 "rejected": int((g.status == "rejected").sum()),
                 "same_layer_on_prior_honest": int(prev_pass.layers.str.contains(layer, regex=False).sum()),
                 "prior_honest_packets": len(prev_pass)})
segs = pd.DataFrame(segs)
segs.to_csv(os.path.join(res, "live_attack_segments.csv"), index=False)

t = pd.to_datetime(d.host_time, format="%H:%M:%S.%f")
win = (d.host_time >= "12:27") & (d.host_time < "12:55")
f, axes = plt.subplots(3, 1, figsize=(7.2, 5.4), sharex=True)
for ax, col, label, ylim in zip(axes, ("z_right", "z_accel", "z_temp"),
                                ("load cell R (z)", "accelerometer (z)", "temperature (z)"), ((-24, 10), (-5, 30), (-5, 2))):
    ax.plot(t[win], d[col][win].clip(*ylim), color=BLUE, lw=0.9)
    for y in (3.2, -3.2):
        ax.axhline(y, color=ORANGE, lw=0.8, ls="--")
    ax.set_ylim(*ylim)
    ax.set_ylabel(label)
    for _, g in d[win].groupby(seg_id[win]):
        if g.relay.iloc[0] != "pass":
            ax.axvspan(t[g.index[0]], t[g.index[-1]], color=ORANGE, alpha=0.12)
names = {"offset": "offset", "scale": "scale", "freeze": "freeze", "replay": "replay", "drop": "drop", "tamper": "tamper",
         "freshreplay": "fresh replay", "delay": "delay", "burst": "burst", "fault": "fault"}
for _, g in d[win].groupby(seg_id[win]):
    if g.relay.iloc[0] != "pass":
        axes[0].text(t[g.index[len(g) // 2]], 10.8, names[g.relay.iloc[0]], rotation=90, fontsize=6.5, ha="center", va="bottom")
axes[-1].xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%H:%M"))
axes[-1].set_xlabel("time on 2 November 2026 (shaded = attack button active)")
f.tight_layout(rect=(0, 0, 1, 0.95))
f.savefig(os.path.join(fig, "report_live_run.png"))
plt.close(f)

with open(os.path.join(res, "report_summary.json"), "w") as fh:
    json.dump(summary, fh, indent=1)
print(met.to_string(index=False))
print(pd.DataFrame(ins).to_string(index=False))
print(tc.pivot_table(index="test_id", columns="correction", values="z").round(2).to_string())
print(sig.to_string(index=False))
print(pd.DataFrame(fa).to_string(index=False))
print(segs.to_string(index=False))
print(json.dumps(summary, indent=1))
