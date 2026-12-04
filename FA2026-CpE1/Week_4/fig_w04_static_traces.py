"""Before/after traces for the Week 4 static spoofing family (report Figure 5.1).
Reads the frozen Week 4 physical episode CSVs only. The attacks are persistent from the
first record, so "before" is the carrier value kept in the _true / ground_truth columns.
Usage: python fig_w04_static_traces.py <Week_4 dir> <out.png>"""
import sys, pandas as pd, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
w4, out = sys.argv[1], sys.argv[2]
ph = lambda n: pd.read_csv(f"{w4}/physical/{n}.csv")
s1, s2, s3 = (ph(f"w04_A1-1_loadkg_{s}_r01_phys") for s in ("S1", "S2", "S3"))
gain = ph("w04_A1-3_loadkg_S3_r02_phys")
run = "T0045"   # 1.0 kg at PR, September 4
fig, (a, b) = plt.subplots(1, 2, figsize=(11, 4), constrained_layout=True)
m = s3["test_id"] == run
t = (s3.loc[m, "time_ms"] - s3.loc[m, "time_ms"].iloc[0]) / 1000
a.plot(t, s3.loc[m, "ground_truth_value"], color="#2b6cb0", lw=1.4, label="before: carrier (true) load")
for d, lab, c in ((s1, "S1 offset +0.003 kg", "#94a3b8"), (s2, "S2 offset -0.007 kg", "#f08c00"), (s3, "S3 offset +0.020 kg", "#c92a2a")):
    a.plot(t, d.loc[d["test_id"] == run, "load_kg_tx"], color=c, lw=1, label=f"after: {lab}")
a.set_title(f"A1.1 constant offset, run {run} (1.0 kg at PR)", fontsize=10, loc="left")
a.set_xlabel("time in run (s); attack active from the first record"); a.set_ylabel("load (kg)")
a.legend(fontsize=8); a.grid(alpha=.3)
g = gain.copy()
g["lf_true"] = g["lc_left_true"] / g["lc_total_true"]
r = g.groupby(["test_id", "position_code", "applied_load_kg"])[["lf_true", "left_fraction_tx", "left_fraction_expected"]].median().reset_index()
r = r[r["position_code"].isin(["PL", "PC", "PR"])]
xpos = {"PL": 0, "PC": 1, "PR": 2}
x = r["position_code"].map(xpos)
b.scatter(x - 0.12, r["lf_true"], s=22, color="#2b6cb0", label="before: true left fraction")
b.scatter(x + 0.12, r["left_fraction_tx"], s=22, color="#c92a2a", marker="s", label="after: LC_LEFT_GAIN 1.0 to 0.98")
b.scatter(x, r["left_fraction_expected"], s=60, color="k", marker="_", label="twin expected")
b.set_xticks([0, 1, 2]); b.set_xticklabels(["left (PL)", "center (PC)", "right (PR)"])
b.set_ylabel("left cell share of total load (run median)")
b.set_title("A1.3 falsified left gain: a 0.005 shift, inside the run-to-run spread", fontsize=10, loc="left")
b.legend(fontsize=8); b.grid(alpha=.3)
fig.suptitle("Week 4 static spoofing on ME-2 September 4 static runs: before and after", fontsize=11, x=0.01, ha="left")
fig.savefig(out, dpi=150)
print(r.groupby("position_code")[["lf_true", "left_fraction_tx", "left_fraction_expected"]].median())
print("wrote", out)
