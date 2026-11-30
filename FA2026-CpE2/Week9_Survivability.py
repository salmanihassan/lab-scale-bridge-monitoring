"""
Week 9: survivability metrics and the script that measures them.

Definitions (see outputs/Week9_Survivability_Metric_Definitions.docx):

  channel   one monitored data stream: S1 load cell L, S2 accelerometer, S3 load cell R, S4 temperature, S4 humidity (C = 5)
  state     of one channel at one packet, from two facts: is it really under attack/faulty (truth) and has the detector flagged it
              HEALTHY      not attacked, not flagged            data is trusted and the trust is correct
              FALSE_ALARM  not attacked, flagged                data is thrown away for no reason
              DEGRADED     attacked, flagged                    the system knows; the channel is quarantined
              FAILED       attacked, NOT flagged                silent failure: the system still trusts bad data
  coverage            true coverage = HEALTHY channels / C. Target: stay at or above 80% (4 of 5 channels).
  visible coverage    (channels not flagged) / C, which is what an operator would believe.
  silent-failure gap  visible coverage - true coverage = FAILED / C (zero is the goal)
  time-to-detection   packets (and seconds at the packet interval) from the attack start to the first flag on that channel
  detection rate      share of attacked channels flagged at least once during the attack
  false-alarm time    share of clean channel-packets flagged after the baseline is learned

The detector under test is the live monitor (demo_live/live_server.py Monitor: AES/HMAC/freshness checks, digital twin
for the load cells and accelerometer, learned baseline for temperature and humidity). Attacks are injected into signed,
encrypted packets exactly as the network relay would. Run:   python Week9_Survivability.py
"""
import argparse
import os
import sys
import warnings

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
DEMO = os.path.join(HERE, "demo_live")
sys.path.insert(0, DEMO)

CHANNELS = ["strain_left", "accel", "strain_right", "temp", "hum"]
LABEL = {"strain_left": "S1 load cell L", "accel": "S2 accelerometer", "strain_right": "S3 load cell R",
         "temp": "S4 temperature", "hum": "S4 humidity"}
HEALTHY, FALSE_ALARM, DEGRADED, FAILED = 0, 1, 2, 3
STATE_NAME = {0: "healthy", 1: "false alarm", 2: "degraded", 3: "failed"}
COVERAGE_TARGET = 0.80          # from the project spec
TTD_TARGET_S = 10.0             # PLACEHOLDER: no target in the spec yet; confirm with the advisor
PACKET_INTERVAL_S = 3.0         # assumed firmware publish interval (Week 7 assumed 0.26 s; confirm)


# ----------------------------------------------------------------------------------------------------- the metrics
def channel_states(attacked, flagged):
    """attacked, flagged: boolean arrays [packets, channels]  ->  integer state array of the same shape."""
    a, f = np.asarray(attacked, bool), np.asarray(flagged, bool)
    s = np.full(a.shape, HEALTHY)
    s[~a & f] = FALSE_ALARM
    s[a & f] = DEGRADED
    s[a & ~f] = FAILED
    return s


def coverage_series(states):
    """True coverage, visible coverage and silent-failure gap at every packet."""
    c = states.shape[1]
    true_cov = (states == HEALTHY).sum(axis=1) / c
    visible = ((states == HEALTHY) | (states == FAILED)).sum(axis=1) / c      # everything not flagged
    return true_cov, visible, visible - true_cov


def time_to_detection(attacked, flagged):
    """Packets from the first attacked packet to the first flag, per attacked channel (NaN = never detected)."""
    out = {}
    for j in range(attacked.shape[1]):
        idx = np.flatnonzero(attacked[:, j])
        if len(idx) == 0:
            continue
        hit = np.flatnonzero(flagged[idx[0]:idx[-1] + 1, j])
        out[j] = float(hit[0]) if len(hit) else np.nan
    return out


def summarize(attacked, flagged, interval_s=PACKET_INTERVAL_S):
    """All Week 9 metrics for one run. Returns a flat dict."""
    st = channel_states(attacked, flagged)
    tc, vc, gap = coverage_series(st)
    atk_rows = np.flatnonzero(np.asarray(attacked).any(axis=1))
    during = slice(atk_rows[0], atk_rows[-1] + 1) if len(atk_rows) else slice(0, 0)
    ttd = time_to_detection(np.asarray(attacked), np.asarray(flagged))
    det = [v for v in ttd.values() if not np.isnan(v)]
    n_atk_ch = len(ttd)
    atk_cells = np.asarray(attacked).sum()
    clean_cells = (~np.asarray(attacked)).sum()
    return {
        "attacked_channels": n_atk_ch,
        "detection_rate": (len(det) / n_atk_ch) if n_atk_ch else np.nan,
        "ttd_packets": float(np.mean(det)) if det else np.nan,
        "ttd_seconds": float(np.mean(det)) * interval_s if det else np.nan,
        "min_true_coverage": float(tc[during].min()) if len(atk_rows) else float(tc.min()),
        "mean_true_coverage_during": float(tc[during].mean()) if len(atk_rows) else float(tc.mean()),
        "min_visible_coverage": float(vc[during].min()) if len(atk_rows) else float(vc.min()),
        "max_silent_failure_gap": float(gap.max()),
        "share_attacked_degraded": float((st == DEGRADED).sum() / atk_cells) if atk_cells else np.nan,
        "share_attacked_failed": float((st == FAILED).sum() / atk_cells) if atk_cells else np.nan,
        "false_alarm_share": float((st == FALSE_ALARM).sum() / clean_cells) if clean_cells else np.nan,
        "meets_coverage_target": bool((tc[during].min() if len(atk_rows) else tc.min()) >= COVERAGE_TARGET - 1e-9),
    }


# ----------------------------------------------------------------------------------------------------- the harness
def _load_stack():
    import common
    from live_server import Monitor
    from twin import Twin
    return common, Monitor, Twin


class Rig:
    """Generates packets the way the stand-in rig does (twin value + noise) for one steady test condition."""

    def __init__(self, condition, seed, twin, common, interval_s):
        self.rng = np.random.default_rng(seed)
        self.cond, self.twin, self.common = condition, twin, common
        self.interval_ms = int(interval_s * 1000)

    def values(self, k):
        c, r = self.cond, self.rng
        temp = 24.9 + 0.2 * np.sin(k / 40) + r.normal(0, 0.05)
        return {
            "strain_left": self.twin.strain("left", c["load_kg"], c["position"]) + r.normal(0, 2000),
            "strain_right": self.twin.strain("right", c["load_kg"], c["position"], 24.9) + r.normal(0, 5000),
            "accel": max(0.0005, self.twin.accel(c["load_kg"], c["position"], c["pwm"]) + r.normal(0, 0.0006)),
            "temp": temp, "hum": 47.4 + r.normal(0, 0.25),
        }

    def packet(self, k, v, missing=()):
        d = self.common.make_packet(k + 1, (k + 1) * self.interval_ms, v["temp"], v["hum"], v["strain_left"],
                                    v["strain_right"], v["accel"])
        field = {"strain_left": "strain_left", "strain_right": "strain_right", "accel": "accel_rms_g",
                 "temp": "temperature_c", "hum": "humidity"}
        for ch in missing:
            d["telemetry"].pop(field[ch], None)
        if missing:
            self.common.sign(d)
        return d


def run_stream(scenario, seed, n=100, start=40, interval_s=PACKET_INTERVAL_S, condition=None):
    """Run one attack scenario through the live monitor. Returns (attacked, flagged) boolean arrays [n, 5]."""
    common, Monitor, Twin = _load_stack()
    cond = condition or {"load_kg": 0.5, "position": "PC", "pwm": 64}
    twin = Twin()
    mon = Monitor(twin)
    mon.set_condition(cond)
    rig = Rig(cond, seed, twin, common, interval_s)
    kind, chans, mag = scenario["kind"], scenario.get("channels", []), scenario.get("magnitude", 0.0)
    end = scenario.get("end", n)
    sigma = {"strain_left": twin.tolerance["left"], "strain_right": twin.tolerance["right"],
             "accel": twin.tolerance["accel"], "temp": 0.15, "hum": 0.8}
    attacked = np.zeros((n, len(CHANNELS)), bool)
    flagged = np.zeros((n, len(CHANNELS)), bool)
    frozen = {}
    for k in range(n):
        v = rig.values(k)
        active = start <= k < end and kind != "clean"
        missing = ()
        if active:
            if kind == "offset":
                for ch in chans:
                    v[ch] += mag * sigma[ch]
            elif kind == "freeze":
                for ch in chans:
                    frozen.setdefault(ch, v[ch]); v[ch] = frozen[ch]
            elif kind == "dropout_zero":
                for ch in chans:
                    v[ch] = 0.0
            elif kind == "missing":
                missing = tuple(chans)
            for ch in chans:
                attacked[k, CHANNELS.index(ch)] = True
        d = rig.packet(k, v, missing)
        ev = mon.process(common.TOPIC_MONITOR, common.encode_wire(d))
        if ev["status"] == "rejected":
            flagged[k, :] = True                             # the whole packet is thrown away
        elif ev["alert"]:
            for ch in ev["alert"]["all"]:
                if ch in CHANNELS:
                    flagged[k, CHANNELS.index(ch)] = True
    return attacked, flagged


def run_stream_replay(seed, n=100, start=40, interval_s=PACKET_INTERVAL_S, condition=None):
    """Replay attack: from `start`, the attacker re-sends authentic packets from 30 packets earlier."""
    common, Monitor, Twin = _load_stack()
    cond = condition or {"load_kg": 0.5, "position": "PC", "pwm": 64}
    twin = Twin(); mon = Monitor(twin); mon.set_condition(cond)
    rig = Rig(cond, seed, twin, common, interval_s)
    attacked = np.zeros((n, 5), bool); flagged = np.zeros((n, 5), bool); sent = []
    for k in range(n):
        d = rig.packet(k, rig.values(k)); sent.append(d)
        active = k >= start
        if active:
            d = sent[k - 30]
            attacked[k, :] = True
        ev = mon.process(common.TOPIC_MONITOR, common.encode_wire(d))
        if ev["status"] == "rejected":
            flagged[k, :] = True
        elif ev["alert"]:
            for ch in ev["alert"]["all"]:
                if ch in CHANNELS:
                    flagged[k, CHANNELS.index(ch)] = True
    return attacked, flagged


SCENARIOS = [
    {"name": "clean (no attack)", "kind": "clean"},
    {"name": "load cell R +150,000 counts (demo spoof)", "kind": "offset", "channels": ["strain_right"], "magnitude": 150000 / 35238},
    {"name": "load cell L +50,000 counts", "kind": "offset", "channels": ["strain_left"], "magnitude": 50000 / 14316},
    {"name": "temperature +0.8 C", "kind": "offset", "channels": ["temp"], "magnitude": 0.8 / 0.15},
    {"name": "humidity +4 %RH", "kind": "offset", "channels": ["hum"], "magnitude": 4 / 0.8},
    {"name": "accelerometer +0.01 g", "kind": "offset", "channels": ["accel"], "magnitude": 0.01 / 0.00202},
    {"name": "freeze load cells + accelerometer", "kind": "freeze", "channels": ["strain_left", "strain_right", "accel"]},
    {"name": "sensor dropout: load cell R reads 0", "kind": "dropout_zero", "channels": ["strain_right"]},
    {"name": "sensor dropout: accelerometer reads 0", "kind": "dropout_zero", "channels": ["accel"]},
    {"name": "sensor silent: load cell R field missing", "kind": "missing", "channels": ["strain_right"]},
    {"name": "two channels spoofed (L +150k, R +150k)", "kind": "offset", "channels": ["strain_left", "strain_right"], "magnitude": 4.0},
    {"name": "three channels spoofed (L, R, temp)", "kind": "offset", "channels": ["strain_left", "strain_right", "temp"], "magnitude": 6.0},
    {"name": "replay of authentic old packets", "kind": "replay"},
]
SWEEP_TOL = [1.0, 2.0, 3.0, 4.0, 6.0, 10.0]     # right load cell offset size, in tolerances


def run_all(seeds=15, interval_s=PACKET_INTERVAL_S, n=100, start=40):
    rows, timelines = [], {}
    for sc in SCENARIOS:
        per = []
        for s in range(seeds):
            a, f = run_stream_replay(s, n, start, interval_s) if sc["kind"] == "replay" else run_stream(sc, s, n, start, interval_s)
            per.append(summarize(a, f, interval_s))
            if s == 0:
                timelines[sc["name"]] = (a, f)
        df = pd.DataFrame(per)
        row = {"scenario": sc["name"], "kind": sc["kind"],
               "channels": ", ".join(LABEL[c] for c in sc.get("channels", [])) or ("all (whole packet)" if sc["kind"] == "replay" else "-"),
               "seeds": seeds}
        for col in df.columns:
            row[col] = df[col].mean() if df[col].dtype != bool else df[col].mean()
        rows.append(row)
    sweep = []
    for m in SWEEP_TOL:
        sc = {"name": f"R offset {m} tol", "kind": "offset", "channels": ["strain_right"], "magnitude": m}
        per = [summarize(*run_stream(sc, s, n, start, interval_s), interval_s) for s in range(seeds)]
        df = pd.DataFrame(per)
        sweep.append({"offset_tolerances": m, "offset_counts": m * 35238, "detection_rate": df.detection_rate.mean(),
                      "ttd_packets": df.ttd_packets.mean(), "share_attacked_failed": df.share_attacked_failed.mean()})
    return pd.DataFrame(rows), pd.DataFrame(sweep), timelines


def plot_timelines(timelines, path, names):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(len(names), 1, figsize=(8.5, 1.9 * len(names)), sharex=True)
    for ax, name in zip(np.atleast_1d(axes), names):
        a, f = timelines[name]
        tc, vc, gap = coverage_series(channel_states(a, f))
        ax.step(range(len(tc)), tc * 100, where="post", color="#1f4e79", lw=2, label="true coverage")
        ax.step(range(len(vc)), vc * 100, where="post", color="#c1652e", lw=1.2, ls="--", label="visible coverage")
        ax.axhline(COVERAGE_TARGET * 100, color="#b23324", lw=1, ls=":")
        ax.set_ylim(-5, 110); ax.set_ylabel("coverage %"); ax.set_title(name, fontsize=9, loc="left")
        s0 = np.flatnonzero(a.any(axis=1))
        if len(s0):
            ax.axvspan(s0[0], s0[-1] + 1, color="#b23324", alpha=0.07)
    np.atleast_1d(axes)[0].legend(loc="lower left", fontsize=7)
    np.atleast_1d(axes)[-1].set_xlabel("packet number (attack shaded; red dotted line = 80% target)")
    fig.tight_layout(); fig.savefig(path, dpi=150); plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=15)
    ap.add_argument("--interval", type=float, default=PACKET_INTERVAL_S, help="seconds between packets (for time-to-detection in seconds)")
    args = ap.parse_args()
    res, sweep, tl = run_all(args.seeds, args.interval)
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True); os.makedirs(os.path.join(HERE, "figures"), exist_ok=True)
    res.to_csv(os.path.join(HERE, "results", "Week9_Survivability_Scenarios.csv"), index=False)
    sweep.to_csv(os.path.join(HERE, "results", "Week9_Survivability_DetectionSweep.csv"), index=False)
    plot_timelines(tl, os.path.join(HERE, "figures", "Week9_Coverage_Timelines.png"),
                   ["load cell R +150,000 counts (demo spoof)", "two channels spoofed (L +150k, R +150k)",
                    "replay of authentic old packets", "sensor silent: load cell R field missing"])
    pd.set_option("display.width", 220, "display.max_colwidth", 48)
    show = res[["scenario", "detection_rate", "ttd_packets", "min_true_coverage", "max_silent_failure_gap",
                "share_attacked_failed", "false_alarm_share", "meets_coverage_target"]].round(3)
    print(show.to_string(index=False))
    print("\nDetection sweep, right load cell offset:"); print(sweep.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
