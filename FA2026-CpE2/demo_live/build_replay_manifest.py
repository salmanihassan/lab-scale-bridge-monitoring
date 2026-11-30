#!/usr/bin/env python3
"""
build_replay_manifest.py: pick a few ME-2 recorded runs for the Plan B player and write replay_runs.json.

Conditions come from the twin refit's relabelling (Week3_FeatureExtractor.load_redo_runs), so a run is labeled by what its
data says it is, as ME asked. Each entry points at the run's raw 100 Hz CSV. Run once (needs the research folder + ME-2 data):

    ~/Documents/Research/cpe2_env/bin/python3 build_replay_manifest.py
"""
import glob
import json
import os
import sys
import warnings

warnings.filterwarnings("ignore")
RESEARCH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the folder that holds demo_live and the weekly scripts
sys.path.insert(0, RESEARCH)
os.chdir(RESEARCH)

from Week3_FeatureExtractor import NEW_MASTER_PATH, load_redo_runs  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(RESEARCH, os.path.dirname(NEW_MASTER_PATH))
POS = {"PL": "left", "PC": "center", "PR": "right"}
WANT = ["T0170", "T0173", "T0188", "T0191", "T0203", "T0226"]      # static runs that play with no false flags (T0176 and T0185 flag the accelerometer)
DAY = {"918 load variation": "9/18", "918 vibration variation": "9/18", "918_freq": "9/18", "9_25_loadvib": "9/25"}

runs = load_redo_runs().set_index("test_id")
pick = list(WANT)
nolo = runs[(runs.load_kg == 0) & (runs.vibration_pwm == 0) & runs.session.isin(DAY)]
if len(nolo):
    pick.insert(0, nolo.index[0])
out = []
for tid in pick:
    if tid not in runs.index:
        continue
    r = runs.loc[tid]
    files = glob.glob(os.path.join(ROOT, "*", f"*{tid}_*_clean.csv"))
    if not files:
        continue
    load, pos, pwm = float(r.load_kg), str(r.position_code), int(r.vibration_pwm)
    where = "no load" if load == 0 else f"{load:g} kg at {POS.get(pos, pos)}"
    label = f"{DAY.get(r.session, r.session)} {tid}: {where}, motor " + ("off" if pwm == 0 else f"on (PWM {pwm})")
    out.append({"id": tid, "label": label, "path": os.path.relpath(files[0], RESEARCH), "condition": {"load_kg": load, "position": "PC" if load == 0 else pos, "pwm": pwm}})
    print(label)
json.dump(out, open(os.path.join(HERE, "replay_runs.json"), "w"), indent=1)
print("wrote", len(out), "runs")
