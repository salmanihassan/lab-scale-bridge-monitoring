# CpE-2 final technical report

Dimitri Cromarty, Fall 2026. Documentation standard adapted from the REPS Final Technical Report Guidelines
(the original is written for the ME team; AI detection and cybersecurity belong to the CpE report).

| Folder / file | What it is |
| --- | --- |
| `01_report/` | The report as Word and PDF (plus the HTML the PDF is printed from) |
| `scripts/report_analysis.py` | Twin held-out day test, temperature correction, live-board log analysis |
| `scripts/make_diagrams.py` | Architecture and monitor-flow diagrams |
| `scripts/capture_dashboard.py` | Dashboard screenshots (recorded ME-2 run; needs the demo stack running) |
| `scripts/reproduce.py` | Clean-folder reproduction check |
| `scripts/build_report.py` | Rebuilds the report |
| `results/`, `figures/` | Outputs of the scripts |
| `verification/` | Reproduction log and test output, 29 Nov 2026 |
| `DATA_DICTIONARY.md` | Columns of the data files |

The scripts expect this folder to sit inside the Research folder, next to the weekly scripts, `demo_live/` and the
lab repository clone. Run from the Research folder:

    python CpE2_Final_Report/scripts/report_analysis.py --research "$PWD" --out "$PWD/CpE2_Final_Report"
    python CpE2_Final_Report/scripts/make_diagrams.py --out CpE2_Final_Report/figures
    python CpE2_Final_Report/scripts/reproduce.py --research "$PWD" --work /path/to/new/empty/folder
    python CpE2_Final_Report/scripts/build_report.py

PDF printing uses Google Chrome. Never add `demo_live/secrets/` or any keys file to this folder or to git.
