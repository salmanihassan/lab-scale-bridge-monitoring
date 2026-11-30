#!/usr/bin/env python3
"""
reproduce.py: clean-folder reproduction check for the CpE-2 final report.

    python reproduce.py --research <Research folder> --work <new empty folder>

Copies ONLY the listed inputs into the empty folder (no keys; three saved weekly result files are inputs to the confusion matrices), reruns the analyses there, and compares
every regenerated CSV with the reference copy. Pass rule: same shape and columns, text identical, numbers equal to 1e-6
relative (1e-9 absolute). It uses the Python environment it is started with; it is not a fresh-install test.
"""
import argparse
import glob
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import time
from importlib.metadata import version

import numpy as np
import pandas as pd

p = argparse.ArgumentParser()
p.add_argument("--research", required=True)
p.add_argument("--work", required=True)
args = p.parse_args()
src, work = os.path.abspath(args.research), os.path.abspath(args.work)
if os.path.exists(work) and os.listdir(work):
    raise SystemExit("--work must be new or empty")

TWIN = "lab-scale-bridge-monitoring/SP2026-ME2/Fall 2026/Digital Twin Database/Twin Data/cleaned_data"
INPUTS = ["Week3_FeatureExtractor.py", "Week9_Survivability.py", "demo_live/common.py", "demo_live/dtbatch.py",
          "demo_live/live_server.py", "demo_live/twin.py", "demo_live/twin_v2_export.json",
          "CpE2_Final_Report/scripts/report_analysis.py", "CpE2_Final_Report/scripts/make_diagrams.py"]
INPUTS += [os.path.relpath(f, src) for f in sorted(glob.glob(os.path.join(src, "demo_live/logs/session_20261102_*.csv")))]
INPUTS += ["CpE2_Final_Report/scripts/combined_analysis.py", "demo_live/logs/session_20261105_112602.csv",
           "results/Week6_Comparison.csv", "results/Week8_PerSensor_Breakdown.csv", "results/Week8_summary.json",
           "Week5_UnsupervisedModels.py", "Week6_NeuralModels.py"]
INPUTS += [os.path.relpath(f, src) for f in sorted(glob.glob(os.path.join(src, "models/*.joblib")))]

print(f"date      {time.strftime('%Y-%m-%d %H:%M:%S')}")
print(f"system    {platform.platform()}")
print(f"python    {platform.python_version()}")
for pkg in ("numpy", "pandas", "matplotlib", "scikit-learn", "scipy", "paho-mqtt", "aiohttp", "pycryptodome"):
    print(f"package   {pkg} {version(pkg)}")
print("\ninputs copied (sha256, first 12 characters):")
os.makedirs(work, exist_ok=True)
for rel in INPUTS:
    dst = os.path.join(work, rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(os.path.join(src, rel), dst)
    print(f"  {hashlib.sha256(open(dst, 'rb').read()).hexdigest()[:12]}  {rel}")
shutil.copytree(os.path.join(src, TWIN), os.path.join(work, TWIN))
files = sorted(glob.glob(os.path.join(work, TWIN, "**", "*.csv"), recursive=True))
print(f"  + ME-2 cleaned_data folder ({len(files)} CSV files)")
for d in ("results", "figures"):
    os.makedirs(os.path.join(work, d), exist_ok=True)

out = os.path.join(work, "CpE2_Final_Report")
steps = [[sys.executable, os.path.join(out, "scripts/report_analysis.py"), "--research", work, "--out", out],
         [sys.executable, os.path.join(out, "scripts/make_diagrams.py"), "--out", os.path.join(out, "figures")],
         [sys.executable, os.path.join(out, "scripts/combined_analysis.py"), "--research", work, "--out", out],
         [sys.executable, os.path.join(work, "Week9_Survivability.py")]]
for cmd in steps:
    t0 = time.time()
    r = subprocess.run(cmd, cwd=work, capture_output=True, text=True)
    print(f"\nrun       {os.path.basename(cmd[1])}: exit {r.returncode}, {time.time() - t0:.1f} s")
    if r.returncode:
        print(r.stderr[-2000:])
        raise SystemExit(1)

pairs = [(os.path.join(src, "CpE2_Final_Report/results", os.path.basename(f)), f)
         for f in sorted(glob.glob(os.path.join(out, "results", "*.csv")))]
pairs += [(os.path.join(src, "results", n), os.path.join(work, "results", n))
          for n in ("Week9_Survivability_Scenarios.csv", "Week9_Survivability_DetectionSweep.csv")]
print("\ncomparison with the reference results:")
ok_all = True
for ref, new in pairs:
    a, b = pd.read_csv(ref), pd.read_csv(new)
    why = ""
    if list(a.columns) != list(b.columns) or a.shape != b.shape:
        why = f"shape/columns differ {a.shape} vs {b.shape}"
    else:
        for c in a.columns:
            if pd.api.types.is_numeric_dtype(a[c]) and pd.api.types.is_numeric_dtype(b[c]):
                same = np.allclose(a[c].astype(float), b[c].astype(float), rtol=1e-6, atol=1e-9, equal_nan=True)
            else:
                same = a[c].fillna("").astype(str).equals(b[c].fillna("").astype(str))
            if not same:
                why += f"column {c} differs; "
    ok_all &= not why
    print(f"  {'PASS' if not why else 'DIFF'}  {os.path.basename(new)}  ({len(b)} rows) {why}")
figs = sorted(glob.glob(os.path.join(out, "figures", "*.png"))) + sorted(glob.glob(os.path.join(work, "figures", "*.png")))
print("\nfigures regenerated:")
for f in figs:
    print("  ", os.path.basename(f))
print("\nRESULT:", "all compared CSVs match" if ok_all else "differences found (see DIFF lines)")
