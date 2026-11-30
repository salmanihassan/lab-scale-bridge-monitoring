# FA2026 CpE-2: anomaly detection, live monitor and dashboard

Dimitri Cromarty, Howard University, REPS Fall 2026.

**Start here: [`demo_live/GUI_AND_RUN_GUIDE.md`](demo_live/GUI_AND_RUN_GUIDE.md)** explains how the dashboard works and how to
run the demo, the tests and every analysis.

| Path | What it is |
| --- | --- |
| `Week1_*` to `Week9_*` | Weekly scripts, notebooks and their small result files |
| `Week7_Selected_Configuration.json` | The selected detection rule and thresholds (provisional) |
| `results/`, `figures/`, `models/` | Weekly outputs and saved Week 5 and 6 models (load only models you trust: joblib files run code when loaded) |
| `demo_live/` | Attack relay, monitor, dashboard, digital twin export, recorded-run player, stand-in rig, tests |
| `demo_live/logs/` | The 2 and 5 November live-board session logs used in the report |
| `CpE2_Final_Report/` | Scripts, results and verification logs behind the report numbers (report documents not included) |
| `ADXL345_CC3220_firmware/` | Earlier ADXL345 firmware build for ME |

Not in this folder, on purpose: signing keys and broker passwords (`demo_live/secrets/`), and CpE-1's datasets
(`Fall_CpE1_W04_StaticSpoofing.csv`, `Fall_CpE2_LabeledDataset_Week11_FaultInjection.csv`). ME-2 data is read from this
repository; see the setup section of the guide.

Status notes: thresholds are provisional. On the live board, honest traffic still raised alerts from the accelerometer and
temperature channels more often than the project target.
