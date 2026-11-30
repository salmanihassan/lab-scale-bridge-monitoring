"""
export_twin.py: freeze the Week 3 digital twin (v2) into twin_v2_export.json so the live server needs neither the
research folder nor the ME-2 data to run. Run from anywhere:

    python3 export_twin.py
"""
import json
import os
import sys
import warnings

warnings.filterwarnings("ignore")
RESEARCH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the folder that holds demo_live and the weekly scripts
sys.path.insert(0, RESEARCH)
os.chdir(RESEARCH)

from Week3_FeatureExtractor import DigitalTwinV2, fit_runs, load_redo_runs, thermal_coefficients  # noqa: E402

runs = load_redo_runs()
fit = fit_runs(runs)
k = float(thermal_coefficients().slope_right.mean())
tw = DigitalTwinV2(fit, temp_coef={"right": k})

# Day-to-day zero shift. ME could not re-run no-load baselines, so each day's zero is estimated from the far cell (the
# cell the mass is NOT over: left cell with the mass at the right end, right cell with the mass at the left end).
# On 9/18 this estimator matches the measured no-load level to 0.9k (left) and 2.9k (right) counts.
import numpy as np  # noqa: E402
L, R = "lc_left_median", "lc_right_median"
fit = fit.copy()
fit["day"] = np.where(fit.session.str.startswith("918"), "0918", "0925")
zest = {d: {"left": float(g[(g.position_code == "PR") & (g.load_kg <= 0.5)][L].median()),
            "right": float(g[(g.position_code == "PL") & (g.load_kg <= 0.5)][R].median())} for d, g in fit.groupby("day")}
diffs = {"left": [], "right": []}
for (pos, load), g in fit[fit.load_kg > 0].groupby(["position_code", "load_kg"]):
    m = g.groupby("day")[[L, R]].median()
    if len(m) == 2:
        for cell, col in (("left", L), ("right", R)):
            diffs[cell].append((m.loc["0925", col] - zest["0925"][cell]) - (m.loc["0918", col] - zest["0918"][cell]))
tol_tared = {c: float(np.sqrt((np.array(v) ** 2).mean())) for c, v in diffs.items()}
tol_tared["accel"] = float(tw.tolerance["accel"])

out = {
    "source": "DigitalTwinV2 fit on ME-2 sessions 9/18 + 9/25 (see Week 3 report)",
    "n_fit_runs": int(len(fit)),
    "levels": {f"{cell}|{pos}": {str(load): float(v) for load, v in pts.items()} for (cell, pos), pts in tw.tables.items()},
    "tolerance": {c: float(v) for c, v in tw.tolerance.items()},
    "accel_means": {f"{pos}|{int(pwm)}": float(v) for (pos, pwm), v in tw.accel_means.items()},
    "zero_nominal": {"left": float(tw.tables[("left", "PC")][0.0]), "right": float(tw.tables[("right", "PC")][0.0])},
    "zero_day_estimates": zest,
    "tolerance_tared": tol_tared,
    "temp_ref_right": float(tw.temp_ref["right"]),
    "temp_coef_right": float(k),
}
dest = os.path.join(os.path.dirname(os.path.abspath(__file__)), "twin_v2_export.json")
json.dump(out, open(dest, "w"), indent=1)
print("wrote", dest)
print("tolerance after zeroing:", {c: round(v, 4) for c, v in tol_tared.items()}, "| day zeros:", zest)
print("tolerance:", {c: round(v, 4) for c, v in out["tolerance"].items()}, "| fit runs:", out["n_fit_runs"])
