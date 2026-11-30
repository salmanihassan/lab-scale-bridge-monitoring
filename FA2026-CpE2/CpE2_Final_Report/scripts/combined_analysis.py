#!/usr/bin/env python3
"""
combined_analysis.py: the extra numbers in the combined CpE-1 + CpE-2 report.

    python combined_analysis.py --research <Research folder> --out <CpE2_Final_Report folder>

1. Confusion matrices on the unseen test windows, rebuilt from the saved Week 6 and Week 8 results.
2. The 5 November demo log: delivery against the node's console count, replay and honest-traffic results.
3. Stolen-key (re-signed) and keyless attack segments of the 2 November run.
4. Network arrival offset on the live logs.
5. Resource cost on this computer: monitor time per batch, model inference time per window, model file sizes.
Everything except the timings in step 5 is deterministic.
"""
import argparse
import glob
import json
import os
import platform
import sys
import time
import warnings

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
p = argparse.ArgumentParser()
p.add_argument("--research", required=True)
p.add_argument("--out", required=True)
args = p.parse_args()
research, out = os.path.abspath(args.research), os.path.abspath(args.out)
res = os.path.join(out, "results")
logs = os.path.join(research, "demo_live", "logs")

# 1. confusion matrices ------------------------------------------------------------------------------------------
TEST_WINDOWS = {10: 111, 30: 91, 50: 71}        # unseen clean test windows per W; each of 15 attack conditions has as many
rows = []
w6 = pd.read_csv(os.path.join(research, "results", "Week6_Comparison.csv"))
for _, r in w6.iterrows():
    n = TEST_WINDOWS[int(r.W)]
    fp, tp = r["test FAR"] * n, r["recall (all 15)"] * 15 * n
    assert abs(fp - round(fp)) < 1e-3 and abs(tp - round(tp)) < 1e-3, (r.model, r.W, fp, tp)
    rows.append({"detector": r.model, "threshold": "tuned for 2% false alarms", "W": int(r.W), "TP": round(tp),
                 "FN": 15 * n - round(tp), "FP": round(fp), "TN": n - round(fp)})
w8 = pd.read_csv(os.path.join(research, "results", "Week8_PerSensor_Breakdown.csv"))
assert (w8.groupby(["W", "tier"]).size() == 15).all()
clean = json.load(open(os.path.join(research, "results", "Week8_summary.json")))
for (W, tier), g in w8.groupby(["W", "tier"]):
    tp = int(round((g.detected * g.windows).sum()))
    rows.append({"detector": "Selected window rule", "threshold": f"{tier} (budget based)", "W": int(W), "TP": tp,
                 "FN": int(g.windows.sum()) - tp, "FP": 0, "TN": TEST_WINDOWS[int(W)]})
assert clean["clean_false_alarms"] == 0 and clean["clean_windows"] == TEST_WINDOWS[10] + TEST_WINDOWS[50]
cm = pd.DataFrame(rows)
cm["recall"] = cm.TP / (cm.TP + cm.FN)
cm["false_alarm_rate"] = cm.FP / (cm.FP + cm.TN)
cm.to_csv(os.path.join(res, "confusion_matrices.csv"), index=False)

# 2. the 5 November demo -----------------------------------------------------------------------------------------
d = pd.read_csv(os.path.join(logs, "session_20261105_112602.csv"))
d["layers"] = d.layers.fillna("")
replayed = d[d.relay == "replay"]
passed = d[d.relay != "replay"]
CONSOLE_PUBLISHED, CONSOLE_LAST_SEQ = 857, 910      # from the node console line at 11:40:45 quoted in the CpE-1 draft
upto = passed[passed.seq <= CONSOLE_LAST_SEQ]
honest0 = d[(d.relay == "pass") & (d.load_kg == 0)]
loaded = d[(d.relay == "pass") & (d.load_kg > 0)]
off = d[d.relay == "offset"]
nov5 = {"logged_rows": len(d), "hmac_valid": int((d.integrity == "HMAC valid").sum()), "first_seq": int(passed.seq.iloc[0]),
        "last_seq": int(passed.seq.iloc[-1]), "console_published": CONSOLE_PUBLISHED,
        "live_rows_to_console_seq": len(upto), "replaced_by_replay": len(replayed),
        "accounted_for": len(upto) + len(replayed), "unpublished_gap": CONSOLE_LAST_SEQ - int(passed.seq.iloc[0]) + 1 - CONSOLE_PUBLISHED,
        "replay_rows": len(replayed), "replay_rejected": int((replayed.status == "rejected").sum()),
        "honest_noload_packets": len(honest0), "honest_noload_alerts": int(honest0.alert.notna().sum()),
        "honest_noload_twin_rows": int(honest0.layers.str.contains("Digital twin").sum()),
        "honest_noload_arrival_rows": int(honest0.layers.str.contains("Arrival").sum()),
        "honest_noload_loadcell_over_3.2": int(((honest0.z_left.abs() > 3.2) | (honest0.z_right.abs() > 3.2)).sum()),
        "pass_with_load_selected": len(loaded), "pass_with_load_selected_alerts": int(loaded.alert.notna().sum()),
        "offset_packets": len(off), "offset_load_selected_kg": sorted(float(x) for x in off.load_kg.unique()),
        "offset_left_median_counts": float(off.strain_left.median()), "offset_left_median_z": float(off.z_left.median())}
json.dump(nov5, open(os.path.join(res, "nov5_demo.json"), "w"), indent=1)

# 3. 2 November: with and without the key ------------------------------------------------------------------------
d = pd.read_csv(os.path.join(logs, "session_20261102_122316.csv"))
d["layers"] = d.layers.fillna("")
rows = []
for mode, key in (("offset", True), ("scale", True), ("fault", True), ("freeze", True), ("freshreplay", True),
                  ("tamper", False), ("replay", False), ("delay", False), ("burst", False), ("drop", False)):
    g = d[d.relay == mode]
    rows.append({"mode": mode, "attacker_re_signs": "yes" if key else "no", "packets": len(g),
                 "signature_valid": int((g.integrity == "HMAC valid").sum()), "rejected": int((g.status == "rejected").sum()),
                 "accepted": int((g.status != "rejected").sum())})
pd.DataFrame(rows).to_csv(os.path.join(res, "nov2_key_vs_keyless.csv"), index=False)

# 4. arrival offset ----------------------------------------------------------------------------------------------
rows = []
for name, start, end, label in (("session_20261102_104717.csv", None, "10:52:31", "2 Nov first contact"),
                                ("session_20261102_122316.csv", "12:29", "12:46", "2 Nov honest window"),
                                ("session_20261105_112602.csv", None, "11:39:28", "5 Nov before first attack")):
    s = pd.read_csv(os.path.join(logs, name))
    t = (pd.to_datetime(s.host_time, format="%H:%M:%S.%f") - pd.Timestamp("1900-01-01")).dt.total_seconds() * 1000
    mask = (s.relay == "pass") & (s.host_time < end)
    if start:
        mask &= s.host_time >= start
    o = (t - s.board_ms)[mask]
    o = o - o.cummin()                                  # rise above the best offset seen so far (CpE-1's definition)
    rows.append({"window": label, "packets": len(o), "median_ms": round(float(o.median())), "p95_ms": round(float(o.quantile(0.95))),
                 "p99_ms": round(float(o.quantile(0.99))), "max_ms": round(float(o.max()))})
pd.DataFrame(rows).to_csv(os.path.join(res, "arrival_offset.csv"), index=False)

# 5. resource cost -----------------------------------------------------------------------------------------------
sys.path.insert(0, os.path.join(research, "demo_live"))
sys.path.insert(0, research)
import dtbatch  # noqa: E402
from live_server import Monitor  # noqa: E402
from twin import Twin  # noqa: E402

key = b"k" * 32
keys = {"kbench": ("CC3220SF_NODE_01", key)}
twin = Twin()
rng = np.random.default_rng(1)
payloads = []
for i in range(600):
    noise = lambda base, sd: [int(v) for v in rng.normal(base, sd, 100)]
    b = dtbatch.make_batch("CC3220SF_NODE_01", "kbench", "0000beef", i, i * 1000, noise(315000, 3000), noise(556000, 8000),
                           noise(0, 1), noise(0, 1), noise(233, 1), [24.9, 24.8, 24.7])
    payloads.append(dtbatch.dumps_signed(b, key))
mon = Monitor(twin, keys=keys)
times = []
for pl in payloads:
    t0 = time.perf_counter()
    mon.process("bench", pl)
    times.append((time.perf_counter() - t0) * 1000)
cost = {"computer": platform.platform(), "batch_bytes": len(payloads[-1]), "monitor_batches": len(times),
        "monitor_ms_median": float(np.median(times)), "monitor_ms_p99": float(np.percentile(times, 99)), "models": []}
import joblib  # noqa: E402

for f in sorted(glob.glob(os.path.join(research, "models", "*.joblib"))):
    obj = joblib.load(f)
    entry = {"file": os.path.basename(f), "kilobytes": round(os.path.getsize(f) / 1024, 1)}
    n_feat = len(obj["features"])
    x = np.zeros((1, n_feat))
    if "scorer" in obj:
        run = lambda: obj["scorer"].score(x)                                  # noqa: E731
    else:
        run = lambda: obj["mlp"].predict_proba(obj["scaler"].transform(x))    # noqa: E731
    ts = []
    for _ in range(100):
        t0 = time.perf_counter()
        run()
        ts.append((time.perf_counter() - t0) * 1000)
    entry["ms_per_window_median"] = float(np.median(ts))
    cost["models"].append(entry)
json.dump(cost, open(os.path.join(res, "resource_cost.json"), "w"), indent=1)

print(cm.to_string(index=False))
print(json.dumps(nov5, indent=1))
print(pd.read_csv(os.path.join(res, "nov2_key_vs_keyless.csv")).to_string(index=False))
print(pd.read_csv(os.path.join(res, "arrival_offset.csv")).to_string(index=False))
print(json.dumps(cost, indent=1))
