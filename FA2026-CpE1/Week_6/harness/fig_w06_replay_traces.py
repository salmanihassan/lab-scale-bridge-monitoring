"""Before/after traces for the Week 6 replay family (report Figure 5.x).
Reads the frozen Week 6 episode CSVs only. Usage: python fig_w06_replay_traces.py <Week_6 dir> <out.png>"""
import sys, pandas as pd, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
w6, out = sys.argv[1], sys.argv[2]
eps = [("w06_A2-1_packet_S0_r02", "A2.1 verbatim replay, regressing sequence (r02)", "seq_num"),
       ("w06_A2-2_packet_S0_r03", "A2.2 session-start replay, 20 packets (r03)", "seq_num"),
       ("w06_A2-3_multi_PENDING_r03", "A2.3 fresh-header payload replay, 20 packets (r03)", "temperature_c")]
fig, axs = plt.subplots(len(eps), 1, figsize=(10, 9), constrained_layout=True)
for ax, (name, title, col) in zip(axs, eps):
    d = pd.read_csv(f"{w6}/packet/{name}.csv")
    d["i"] = range(len(d))
    atk = d["attack_active"].astype(str) == "True"
    # REBOOT_RESET and OOO_GAP are accepting verdicts in the Spring receiver (w06_replay_detection_notes.md)
    acc = d["receiver_detection_result"].isin(["ACCEPTED", "REBOOT_RESET", "OOO_GAP"])
    ax.plot(d["i"], d[col], color="#9aa3ad", lw=1, zorder=1)
    ax.scatter(d.loc[~atk, "i"], d.loc[~atk, col], s=12, color="#2b6cb0", label="clean, accepted", zorder=2)
    ax.scatter(d.loc[atk & acc, "i"], d.loc[atk & acc, col], s=40, marker="o", facecolor="#e8590c", edgecolor="k", label="attack, accepted", zorder=3)
    ax.scatter(d.loc[atk & ~acc, "i"], d.loc[atk & ~acc, col], s=60, marker="X", color="#c92a2a", label="attack, rejected", zorder=3)
    if atk.any():
        ax.axvline(d.loc[atk, "i"].min() - 0.5, ls=":", color="k", lw=1)
    verdicts = d.loc[atk, "receiver_detection_result"].value_counts().to_dict()
    ax.set_title(f"{title}   receiver verdicts on attack rows: {verdicts}", fontsize=9, loc="left")
    ax.set_ylabel("sequence number" if col == "seq_num" else "temperature (C), rand() stub")
    ax.grid(alpha=.3)
axs[-1].set_xlabel("packet index in episode (arrival order); dotted line marks injection onset")
axs[0].legend(fontsize=8, loc="upper left")
fig.suptitle("Week 6 replay family on carrier S20260501-02: before and after injection", fontsize=11, x=0.01, ha="left")
fig.savefig(out, dpi=150)
print("wrote", out)
