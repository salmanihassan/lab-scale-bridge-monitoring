#!/usr/bin/env python3
"""make_diagrams.py: the block diagrams in the report. Usage: python make_diagrams.py --out <figures folder>"""
import argparse
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

p = argparse.ArgumentParser()
p.add_argument("--out", required=True)
args = p.parse_args()
os.makedirs(args.out, exist_ok=True)

FILL = {"cpe1": "#fdebd8", "cpe2": "#dce9f8", "ext": "#eceff2"}


def box(ax, x, y, w, h, title, body, kind):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12", fc=FILL[kind], ec="#35465c", lw=0.9))
    ax.text(x + w / 2, y + h - 0.2, title, ha="center", va="top", fontsize=8.2, fontweight="bold")
    ax.text(x + w / 2, y + h - 0.55, body, ha="center", va="top", fontsize=6.8, linespacing=1.35)


def arrow(ax, a, b, label=None, dy=0.1):
    ax.annotate("", xy=b, xytext=a, arrowprops=dict(arrowstyle="-|>", lw=1.0, color="#35465c"))
    if label:
        ax.text((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 + dy, label, ha="center", va="bottom", fontsize=6.2)


def canvas(w, h):
    f, ax = plt.subplots(figsize=(w * 0.72, h * 0.72), dpi=200)
    ax.set_xlim(0, w)
    ax.set_ylim(0, h)
    ax.axis("off")
    return f, ax


def save(f, name):
    f.savefig(os.path.join(args.out, name), bbox_inches="tight", pad_inches=0.05)
    plt.close(f)


# 1. end-to-end architecture
f, ax = canvas(10, 4.6)
box(ax, 0.1, 2.5, 2.1, 1.8, "Bridge testbed", "ME-2 beam and sensors:\n2 load cells (HX711)\nADXL345 accelerometer\n3 DS18B20 probes", "ext")
box(ax, 2.8, 2.5, 2.1, 1.8, "CC3220SF node", "CpE-1 firmware\n100 samples/s\n1 signed batch/s\nHMAC-SHA256", "cpe1")
box(ax, 5.5, 2.5, 1.8, 1.8, "MQTT broker", "Mosquitto on the\nmonitoring laptop\nplain port 1883\n(demo setup)", "cpe2")
box(ax, 7.9, 2.5, 2.0, 1.8, "Attack relay", "mitm_relay.py\npass-through, or one of\n10 attack modes\n(holds the signing key)", "cpe2")
box(ax, 7.9, 0.2, 2.0, 1.7, "Monitor", "live_server.py\nsignature, freshness,\ntiming, payload history,\ntwin residual checks", "cpe2")
box(ax, 5.2, 0.2, 2.1, 1.7, "Dashboard", "live web page\nalerts and the\nlayer that fired,\nscorecard, CSV", "cpe2")
box(ax, 2.5, 0.2, 2.1, 1.7, "Digital twin v2", "lookup tables fit by\nCpE-2 on ME-2 data\n(twin_v2_export.json)", "cpe2")
arrow(ax, (2.22, 3.4), (2.78, 3.4), "wires")
arrow(ax, (4.92, 3.4), (5.48, 3.4), "Wi-Fi")
arrow(ax, (7.32, 3.4), (7.88, 3.4), "MQTT")
arrow(ax, (8.9, 2.48), (8.9, 1.92))
arrow(ax, (7.88, 1.05), (7.32, 1.05))
ax.annotate("", xy=(7.9, 0.45), xytext=(4.62, 0.45), arrowprops=dict(arrowstyle="-|>", lw=1.0, color="#35465c",
            connectionstyle="arc3,rad=0.28"))
ax.text(6.25, -0.32, "expected values", ha="center", fontsize=6.2)
ax.text(0.1, 1.25, "orange: CpE-1\nblue: CpE-2\ngrey: ME", fontsize=6.8, va="center")
save(f, "report_architecture.png")

# 2. monitor decision flow
f, ax = canvas(10, 3.0)
steps = [("1. Format\n& signature", "schema, key,\nHMAC over\nexact bytes"), ("2. Fresh-\nness", "boot id,\nsequence,\nboard time"),
         ("3. Reduce\nbatch", "load medians,\naccel RMS,\n3 temps"),
         ("4. Channel\nchecks", "twin score,\nbaselines,\nfrozen, fault,\nmissing"),
         ("5. Stream\nchecks", "repeats,\narrival time,\npacket loss"), ("6. Verdict", "normal,\nsuspicious,\nrejected +\nlayer name")]
for i, (t, b) in enumerate(steps):
    x = 0.05 + i * 1.68
    ax.add_patch(FancyBboxPatch((x, 0.5), 1.42, 2.1, boxstyle="round,pad=0.02,rounding_size=0.12", fc=FILL["cpe2"], ec="#35465c", lw=0.9))
    ax.text(x + 0.71, 2.38, t, ha="center", va="top", fontsize=7.4, fontweight="bold")
    ax.text(x + 0.71, 1.55, b, ha="center", va="top", fontsize=6.5, linespacing=1.35)
    if i < len(steps) - 1:
        arrow(ax, (x + 1.44, 1.55), (x + 1.66, 1.55))
ax.text(5.0, 0.15, "A packet that fails step 1 or 2 is rejected and never reaches the sensor checks.", ha="center", fontsize=7)
save(f, "report_monitor_flow.png")
print("diagrams written to", args.out)
