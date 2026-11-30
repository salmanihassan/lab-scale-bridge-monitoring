#!/usr/bin/env python3
"""
build_report.py: builds the CpE-2 final technical report (Word and HTML, then PDF with headless Chrome).

    python build_report.py            (run from any folder; writes into CpE2_Final_Report/01_report)

Tables of results are read from the CSV files where practical. Prose numbers come from the weekly reports and from
results/*.csv; the figure and table inventory (Appendix A) records where each one comes from.
"""
import html
import json
import os
import shutil
import subprocess
import sys

import pandas as pd
from docx import Document
from docx.enum.section import WD_ORIENT  # noqa: F401
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
RESEARCH = os.path.dirname(ROOT)
OUT = os.path.join(ROOT, "01_report")
os.makedirs(OUT, exist_ok=True)
NAME = "CpE2_Final_Technical_Report"

B = []                       # blocks
figs, tabs = [], []          # inventory


def H(level, text):
    B.append(("h", level, text))


def P(text):
    B.append(("p", text))


def NOTE(text):
    B.append(("note", text))


def BL(*items):
    B.append(("ul", list(items)))


def NL(*items):
    B.append(("ol", list(items)))


def CODE(text):
    B.append(("code", text.strip("\n")))


def BREAK():
    B.append(("break",))


def TABLE(caption, rows, widths, source):
    tabs.append((len(tabs) + 1, caption, source))
    B.append(("table", len(tabs), caption, rows, widths))


def FIG(path, caption, source, width=6.4):
    full = path if os.path.isabs(path) else os.path.join(RESEARCH, path)
    if not os.path.exists(full):
        sys.exit(f"missing figure: {full}")
    figs.append((len(figs) + 1, caption, source))
    local = os.path.join(OUT, "figures", os.path.basename(full))
    os.makedirs(os.path.dirname(local), exist_ok=True)
    shutil.copy2(full, local)
    B.append(("fig", len(figs), local, caption, width))


def RECORD(title, **kw):
    """The experiment record template of the REPS guidelines."""
    order = ["objective", "setup", "conditions", "procedure", "data", "processing", "results", "interpretation", "reproduction"]
    assert sorted(kw) == sorted(order), title
    tabs.append((len(tabs) + 1, f"Experiment record: {title}", "this report"))
    B.append(("table", len(tabs), f"Experiment record: {title}", [["Field", "Content"]] + [[k.capitalize(), kw[k]] for k in order],
              [1.15, 5.35]))


def csv(rel):
    return pd.read_csv(os.path.join(RESEARCH, rel))


held = csv("CpE2_Final_Report/results/twin_heldout_metrics.csv")
insample = csv("CpE2_Final_Report/results/twin_insample_metrics.csv")
fa = csv("CpE2_Final_Report/results/live_honest_by_channel.csv")
segs = csv("CpE2_Final_Report/results/live_attack_segments.csv")
sig = csv("CpE2_Final_Report/results/live_signature_failures.csv")
tcorr = csv("CpE2_Final_Report/results/twin_temperature_correction.csv")
S = json.load(open(os.path.join(ROOT, "results", "report_summary.json")))
hw, fc = S["honest_window"], S["first_contact"]
twin = json.load(open(os.path.join(RESEARCH, "demo_live", "twin_v2_export.json")))
W9 = csv("results/Week9_Survivability_Scenarios.csv")

# ============================================================================================ front matter
B.append(("title",
          "AI-Based Anomaly Detection and Live Monitoring for a Sensor-Driven Bridge Digital Twin",
          ["Final Technical Report, Computer Engineering (CpE-2)",
           "REPS Project: Cybersecurity Assurance via AI-Driven Digital Twins for Transportation Safety",
           "Author: Dimitri Cromarty  |  Advisor: Dr. Hassan Salmani, Design for Dependability Lab  |  Howard University",
           "Reporting period: Fall 2026  |  Version 1.0 draft for author review  |  November 29, 2026"]))

H(1, "About this report")
P("This report documents the CpE-2 work: the features and detection models, the survivability metrics, the live monitoring "
  "pipeline and dashboard, and their evaluation. It follows the documentation standard of the REPS Final Technical Report "
  "Guidelines (revised November 2026). Those guidelines are written for the Mechanical Engineering team and place AI anomaly "
  "detection and cybersecurity evaluation in a separate Computer Engineering report, so their chapter structure, experiment "
  "record template and evidence rules are adapted here to the CpE-2 scope. Physical testbed construction and sensor calibration "
  "belong to the ME report and are summarized only as far as needed to understand the inputs.")
P("Evidence labels used throughout: measured on hardware (data from the physical rig or board), recorded data (real "
  "measurements replayed later), simulated (a software stand-in), and not performed or not available.")

H(2, "Authorship and contributions")
TABLE("Contribution statement by subsystem", [
    ["Subsystem or item", "Primary contributor", "CpE-2 role"],
    ["Bridge testbed, sensors, loading, ME-2 datasets", "ME team (ME-1, ME-2)", "Uses the data; reported data questions to ME"],
    ["CC3220SF Wi-Fi acquisition firmware, packet format, keys, receiver self-test", "CpE-1 (Olumide Ogunmakinwa)", "Wrote a compatible verifier"],
    ["Fall static-spoofing attack dataset", "CpE-1", "Loader and signature check"],
    ["Spring packet log", "Spring CpE-1 team", "Analysis"],
    ["Twin v2 fit, residual and timing features", "CpE-2", "Primary (on ME-2 data)"],
    ["Baseline, unsupervised and neural detectors; model selection; thresholds", "CpE-2", "Primary"],
    ["Explainability guide and survivability metrics", "CpE-2", "Primary"],
    ["Attack relay, monitor, dashboard, replay player, tests", "CpE-2", "Primary"],
    ["Live board integration on 2 November 2026", "CpE-1 (board) and CpE-2 (laptop side)", "Joint"],
    ["Every chapter of this report", "CpE-2", "Primary"],
], [3.0, 1.9, 1.6], "weekly reports, repository history")
P("AI assistance: an AI assistant (Anthropic's Claude) was used to help write analysis and pipeline code and to draft this "
  "report. The results in the report come from the scripts and data files listed in Appendix A.")

H(2, "Summary")
BL("The signature check (HMAC) rejected tampered packets but cannot reject a false reading signed with a valid key. A digital "
   "twin comparison is used to test whether authentic readings are physically believable.",
   "On temperature and humidity spoofing that passes cryptography, a window-mean residual z-rule reached AUC 0.86, 0.92 and 0.98 "
   "at windows of 10, 30 and 50 packets, equal to or above an autoencoder, a shallow neural network and an Isolation Forest. "
   "It was selected. It is a statistical rule, not a trained neural network.",
   "Twin held-out day test (0.5 and 1.0 kg): median absolute error 1.6 to 2.1% on the left load cell and 2.8 to 3.0% on the right.",
   f"Live board, 2 November 2026: the first {fc['packets']} untouched packets had no missing sequence numbers and no alerts. No "
   f"signature failure occurred on any packet the relay passed through unchanged. In one run of all 10 attack modes, the layer "
   f"intended to catch each mode fired on every mode.",
   f"The same run also shows a real weakness: in 17 minutes of honest traffic before the first attack, {hw['rows_with_any_alert']} of "
   f"{hw['packets']} packets carried an alert, from the accelerometer and from a drifting room temperature. The load cells raised none.",
   "The results are provisional. Clean learning data is small, attack data on the physical rig was created by the CpE-2 relay "
   "rather than captured from an independent attacker, and the project targets (over 95% accuracy, under 2% false alarms) "
   "have not been demonstrated end to end on the rig.")
B.append(("toc",))
BREAK()

# ============================================================================================ 1
H(1, "Chapter 1. Introduction and Research Objectives")
H(2, "1.1 Motivation and context")
P("Structural health monitoring decides from sensor data whether a structure behaves normally. The data can be wrong because "
  "of noise, temperature drift, a failed sensor, a changed setup, or deliberate manipulation. Cryptography protects data in "
  "transit: a signature shows that a message came from a holder of the key and was not changed afterward. It does not show "
  "that the reading is true. If a key is stolen, or the device itself is compromised, false values carry valid signatures.")
P("A behavioral digital twin gives a second, independent test. It predicts what the sensors should read for a known load "
  "condition. A reading far from the prediction is unusual even when its signature is correct. The twin cannot say why a "
  "reading is unusual: an attack, a fault, a wrong test condition and a real physical event can look alike.")
H(2, "1.2 Research objectives and contributions")
P("The CpE-2 objectives, taken from the weekly specifications, were:")
NL("Build features that measure deviation from expected behavior (twin residuals and packet timing).",
   "Benchmark rule-based detectors, unsupervised models and lightweight neural models, then select a model and thresholds.",
   "Explain what each alert means and which sensor causes it.",
   "Define survivability metrics (coverage under attack and time to detection) and measure them.",
   "Show live data, twin expectations, alerts and attack results on a Python-served dashboard.")
P("Research questions, adapted from the guideline's publication questions to the detection side:")
TABLE("Research questions and where they are answered", [
    ["Question", "Evidence", "Section"],
    ["RQ1. How well do detectors catch spoofed readings that pass cryptography?", "AUC, recall, false-alarm rate on unseen windows", "6.4 to 6.7"],
    ["RQ2. How accurate is the twin reference on a day it was not fit on, and does temperature correction help?", "Held-out day errors; 10/9 before and after", "6.2, 6.3"],
    ["RQ3. How does the system degrade when channels are attacked or lost?", "Coverage and time to detection (simulated)", "6.9"],
    ["RQ4. Does the pipeline work with the real board?", "2 November 2026 session logs", "6.11, 6.12"],
    ["RQ5. Can the results be reproduced?", "Clean-folder reproduction log", "9.5"],
], [3.4, 2.2, 0.9], "this report")
H(2, "1.3 Scope and organization")
P("In scope: detection logic, evaluation, the monitoring pipeline and its interfaces. Out of scope: mechanical design and "
  "calibration (ME report) and the board firmware internals (CpE-1 documentation). Chapter 2 describes the system, Chapter 3 "
  "the data, Chapter 4 data preparation and features, Chapter 5 the methods and equations, Chapter 6 the experiments, "
  "Chapter 7 interpretation and survivability, Chapter 8 integration and the demonstration, Chapter 9 reproduction, "
  "Chapter 10 limitations and Chapter 11 conclusions.")

# ============================================================================================ 2
H(1, "Chapter 2. System and Test Environment")
H(2, "2.1 As-built system")
P("Figure 1 shows the system used on 2 November 2026. The board publishes one signed batch per second over Wi-Fi to a "
  "Mosquitto broker on the monitoring laptop. An attack relay sits between the broker topic and the monitor. In pass mode it "
  "forwards every byte unchanged. In an attack mode it drops, delays, corrupts, replays or rewrites messages. The monitor "
  "checks each message and sends the result to a web dashboard.")
FIG("CpE2_Final_Report/figures/report_architecture.png", "End-to-end architecture and ownership of each block.",
    "scripts/make_diagrams.py")
FIG("CpE2_Final_Report/figures/report_dashboard_bridge.png",
    "Dashboard drawing of the rig: two load cells, three temperature probes, and the accelerometer on the vibration motor. "
    "Captured while replaying recorded ME-2 run T0170. The text under the board in the drawing (MKR1000 today) predates the "
    "demo; the 2 November packets came from the CC3220SF.", "scripts/capture_dashboard.py")
H(2, "2.2 Bill of materials (monitoring side)")
TABLE("Hardware and software used by the monitoring pipeline", [
    ["Item", "Version or model", "Purpose"],
    ["Acquisition board", "TI CC3220SF LaunchPad (firmware by CpE-1)", "Reads sensors, signs and publishes"],
    ["Load cells and amplifiers", "2 load cells with HX711", "Left and right support readings (raw counts)"],
    ["Accelerometer", "ADXL345; packet scale 1/256 g per count", "Vibration"],
    ["Temperature probes", "3 DS18B20", "Left end, middle, right end"],
    ["Monitoring computer", "Apple Silicon Mac, macOS 26.5.2", "Broker, relay, monitor, dashboard"],
    ["MQTT broker", "Mosquitto 2.1.2", "Message transport"],
    ["Python", "3.14.6 with numpy 2.5.3, pandas 3.0.5, scikit-learn 1.9.1, scipy 1.18.1", "Analysis and monitor"],
    ["Libraries", "paho-mqtt 2.1.0, aiohttp 3.14.5, pycryptodome 4.2.0, matplotlib 3.11.2", "MQTT, web server, legacy crypto, plots"],
    ["Network", "Phone hotspot; laptop given a manual IPv4 address", "Board-to-laptop link"],
    ["Mechanical parts, dimensions, sensor coordinates", "Not available in CpE-2 files", "See the ME report"],
], [2.0, 2.9, 1.6], "environment inspection, CpE-1 README")
H(2, "2.3 Setup procedure")
P("The setup steps, commands and pass checks are given in Chapter 9 and in Section 8.2.")
H(2, "2.4 Assumptions, threat model and limits")
BL("Threat model: the attacker controls the path between broker and monitor. For content-changing attacks (offset, scale, "
   "fresh-header replay, freeze, simulated fault) the attacker is assumed to hold the board's signing key. This is the case in "
   "which cryptography alone cannot help.",
   "The demo broker accepted anonymous connections on plain MQTT (port 1883). Packets were signed but not encrypted. This is "
   "not a production configuration. CpE-1's TLS configuration was not used.",
   "The test condition (load mass, position, motor command) is entered by the operator. A wrong entry produces alerts that are "
   "correct about the mismatch but are not attacks.",
   "Load cell channel l1 is taken as left and l2 as right, and temperature probe 3 as the right-cell probe. The empty-bridge "
   "readings on 2 November (about 325,000 and 598,000 counts) are close to the twin's left and right empty-bridge levels "
   f"({twin['zero_nominal']['left']:,.0f} and {twin['zero_nominal']['right']:,.0f}), which is consistent with the channel order "
   "but does not prove it. The probe order has not been confirmed.",
   "No known mass was available during the live session, so the load cells' response to load was not checked on that day.")

# ============================================================================================ 3
H(1, "Chapter 3. Data Sources, Acquisition and Formats")
H(2, "3.1 Datasets")
TABLE("Datasets used", [
    ["Dataset", "Size", "Content", "Origin and caveats"],
    ["Spring packet log", "440 packets: 289 normal, 151 attacked", "Sequence, timestamp, label, receiver verdict", "The Week 1 notebook calls it synthetic and its sample ciphertext is a placeholder pattern. The Week 4 report called it real; treat it as synthetic."],
    ["Fall CpE-1 static spoofing", "7,856 packets: 680 clean, 7,176 attacked", "Spoofed temperature or humidity; signatures valid", "Clean values come from an unseeded rand(); only 428 clean packets are unique"],
    ["ME-2 corrected sessions (9/18, 9/25)", "110 runs used to fit the twin", "Load-cell medians, accelerometer RMS, temperatures", "Measured on hardware by ME-2"],
    ["ME-2 9/11 session", "80 runs", "Same columns", "Different zero; held out as a setup-change check"],
    ["ME-2 10/9 session", "6 no-load runs", "Wind and impact events", "Never used in fitting"],
    ["ME-2 thermal transients", "2 recordings", "Load cells against temperature", "Source of the temperature coefficient"],
    ["Live board sessions, 2 November", f"{int(sig.rows.sum()):,} logged packets", "Monitor verdict per packet", "Measured on hardware; operator and rig changes during some sessions"],
    ["Stand-in rig", "Generated on demand", "Twin-consistent readings with noise", "Simulated; used for tests and Week 9"],
], [1.45, 1.35, 1.5, 2.2], "weekly reports; live_signature_failures.csv")
NOTE("The 9/4 ME-2 session was scrapped because the beam was over-constrained. It is not used by twin v2.")
H(2, "3.2 Acquisition pipeline and packet format")
P("The board samples the accelerometer and both load cells every 10 ms and the temperature probes once per second. Each "
  "second it sends one JSON message of schema dt-batch/1.1 on topic bridge/CC3220SF_NODE_01/batch. During integration CpE-1 "
  "asked the monitor to accept the label dt-batch/1.2 as well. The 1.2 specification was not available; the monitor applies "
  "the 1.1 field rules to both labels, and the board's packets passed those rules.")
TABLE("dt-batch packet fields", [
    ["Field", "Type and unit", "Meaning"],
    ["schema, kid, device_id", "string", "Format version, key identifier, sender"],
    ["boot_id", "8 hex characters", "New value at every boot"],
    ["seq", "integer from 0", "Batch number within a boot"],
    ["fs_hz, n", "integer", "Sample rate (100) and samples per batch (100)"],
    ["t0_ms, dt_ms[n]", "ms, board clock", "Time of first sample; offsets of each sample"],
    ["ax, ay, az [n]", "raw counts; null if failed", "Acceleration; g = counts x accel_lsb_g (0.00390625)"],
    ["l1, l2 [n]", "HX711 raw counts; null if invalid", "Load cells"],
    ["l1_new, l2_new", "string of 0/1", "Whether each sample is a new conversion"],
    ["temp_c[3]", "degrees C; null if failed", "Three probes"],
    ["diag", "object", "Board counters (uptime, failures, drops)"],
    ["mac", "64 hex characters", "HMAC-SHA256 over all bytes before this field"],
], [1.6, 1.8, 3.1], "CpE-1 README and demo_live/dtbatch.py")
P("The monitor reduces each batch to the values the twin compares: the median of the valid counts of each load cell, the "
  "dynamic RMS of the z-axis acceleration (mean removed, so gravity is excluded), and the three temperatures.")
H(2, "3.3 Data dictionary and sample records")
TABLE("Live session log (demo_live/logs/session_*.csv)", [
    ["Column", "Unit or values", "Meaning"],
    ["host_time", "HH:MM:SS.mmm, laptop clock", "Arrival time"],
    ["seq, board_ms", "integer, ms", "Batch number and board time"],
    ["status", "normal, suspicious, rejected", "Monitor verdict"],
    ["integrity, fresh", "text", "Signature result; ACCEPTED, GAP, REPLAY, DUPLICATE and similar"],
    ["load_kg, position, pwm", "kg; PL, PC, PR; 0-255", "Operator-entered test condition"],
    ["strain_left, strain_right", "raw counts (name is historical: load-cell reading, not strain)", "Batch medians"],
    ["accel_rms_g, temp_c, humidity", "g, C, %RH", "Reduced values; humidity is empty because the board has no humidity sensor"],
    ["z_left, z_right, z_accel, z_temp", "tolerances", "Residual divided by tolerance; empty when not scored"],
    ["alert, layers, relay", "text", "Alert category, layers that fired, relay mode"],
], [1.9, 2.0, 2.6], "demo_live/live_server.py")
P("Sample record, honest board packet, 2 November (columns as above):")
CODE("10:48:17.429,42,42168,normal,HMAC valid,ACCEPTED,0.0,PC,0,325069,597896,0.0035,24.75,,\n0.7,0.85,-0.62,0.05,,,pass")
TABLE("Other analysis files", [
    ["File", "Key columns"],
    ["Fall_CpE1_W04_StaticSpoofing.csv", "packet_id, seq_num, timestamp_ms, attack_type, attack_parameter, encrypted_hex, decrypted, hmac, detection_result, notes"],
    ["Week3_Residual_Features.csv", "test_id, session, role, position_code, load_kg, vibration_pwm, residual and z for both load cells and acceleration"],
    ["Week3_Timing_Features.csv", "packet_id, label, inter_arrival_time (ms), time_jitter (ms), seq_gap, time_consistency (ms), packet_missing"],
    ["ME2_master_features.csv (ME-2)", "test_id, source_subfolder, load_kg, position_code, vibration_pwm, load-cell medians, temperatures, accel_z_dynamic_rms_g, test_condition"],
], [2.2, 4.3], "file headers")

# ============================================================================================ 4
H(1, "Chapter 4. Data Preparation and Features")
H(2, "4.1 Cleaning, exclusions and splits")
BL("ME-2 labels were entered by hand. ME advised taking a run as what its data shows. Run T0230, labeled 0.5 kg, reads as "
   "1 kg and was relabeled. The original label is kept in the data frame.",
   "One extreme run, T0182, was cut under a fixed rule: more than 8 robust standard deviations from its own condition's median "
   "and more than 2 tolerances from the twin on the same channel. Its right cell read 3% below two replicates that agree.",
   "Runs more than 100,000 counts from their replicates, and runs failing ME's quality report, are excluded from the fit.",
   "Raw ME-2 files are read only; cleaning happens in memory.")
H(3, "A leakage problem found and corrected")
P("All clean Fall sessions repeat identical temperature and humidity at each sequence number, because the firmware used an "
  "unseeded random generator. An earlier Week 5 split by session placed values identical to the training data in the tuning "
  "set (188 of 214 packets). The split was changed to sequence ranges: packets up to sequence 254 (188 packets) for training, "
  "then 120 for tuning and 120 for testing, with a check that nothing overlaps. Results from the leaky split are archived and "
  "are not reported. Week 4's false-alarm figures are still measured on a session in which 188 of 428 packets repeat the "
  "values used for fitting, and should not be read as confirmed rates.")
H(2, "4.2 Residual features")
P("For channel c with measured value y, twin prediction y-hat for the current condition, and tolerance s:")
CODE("residual   r_c = y_c - yhat_c(load, position, motor command, temperature)\nscore      z_c = r_c / s_c")
P("The score puts sensors with very different units on one scale. Example: with 1 kg at center the twin expects 781,690 counts "
  f"in the left cell and its tolerance is {twin['tolerance']['left']:,.0f}. A reading of 800,000 gives z = 1.3. A reading of 830,000 gives z = 3.4.")
H(2, "4.3 Timing features")
P("From each packet's sequence number and timestamp: inter-arrival time, jitter (difference from the nominal 3000 ms), sequence "
  "gap, rolling standard deviation of the interval over 5 packets, and a missing-packet flag. In the Spring log every valid packet "
  "arrives exactly 3000 ms after the previous one, so only the missing-packet flag separates classes.")
H(2, "4.4 Normalization")
TABLE("Spread before and after normalization on the 110 fit runs", [
    ["Sensor", "Raw residual standard deviation", "z-score standard deviation"],
    ["Left load cell (counts)", "5,362", "0.37"], ["Right load cell (counts)", "12,821", "0.36"], ["Acceleration (g)", "0.0018", "0.89"],
], [2.4, 2.2, 1.9], "Week 3 report")
P("Load-cell z-scores spread less than 1 because the tolerance comes from differences between sessions, which are larger than "
  "the scatter within one session. Timing features are scaled by median and interquartile range.")

# ============================================================================================ 5
H(1, "Chapter 5. Detection Methods and Mathematical Implementation")
H(2, "5.1 Scope, variables and why a lightweight model")
P("Inputs are the signed packet and the operator's test condition. Outputs are a verdict per packet, the layer that fired, and "
  "per-channel scores. A lightweight approach was chosen because the clean data is small, an alert must be explainable, and a "
  "false-alarm rate that can be calculated is preferable to one that can only be estimated from a few windows.")
H(2, "5.2 Processing flow")
FIG("CpE2_Final_Report/figures/report_monitor_flow.png", "Order of checks in the live monitor.", "scripts/make_diagrams.py")
H(2, "5.3 Twin reference model")
P("Load cells use a lookup table for each cell and load position, with straight lines between the tested levels 0, 0.25, 0.5 "
  "and 1.0 kg. Loads outside 0 to 1 kg are clipped, so nothing beyond 1 kg is predicted. Each table entry is the mean over "
  "sessions of the per-session median. Load is treated as a level because readings are not linear in the labeled mass. The "
  "motor has no load-cell term (it moved readings by 0.1 to 2% within a session). Acceleration is the mean dynamic RMS for each "
  "position and motor command. The right cell adds a temperature term:")
CODE(f"yhat_right = table_right(position, load) + k * (T_right - T_ref)\nk = {twin['temp_coef_right']:,.1f} counts per C     T_ref = {twin['temp_ref_right']:.2f} C")
rows = [["Cell and position", "0 kg", "0.25 kg", "0.5 kg", "1.0 kg"]]
for cell in ("left", "right"):
    for pos, label in (("PL", "left end"), ("PC", "center"), ("PR", "right end")):
        t = twin["levels"][f"{cell}|{pos}"]
        rows.append([f"{cell.capitalize()} cell, load at {label}"] + [f"{t[k]:,.0f}" for k in sorted(t, key=float)])
TABLE("Twin load-cell levels (raw counts)", rows, [2.5, 1.0, 1.0, 1.0, 1.0], "demo_live/twin_v2_export.json")
am = twin["accel_means"]
rows = [["Position", "motor 0", "64", "128", "192"]]
for pos, label in (("P00", "no load"), ("PL", "left end"), ("PC", "center"), ("PR", "right end")):
    rows.append([label] + [f"{am[f'{pos}|{p}']:.4f}" if f"{pos}|{p}" in am else "not measured" for p in (0, 64, 128, 192)])
TABLE("Twin dynamic acceleration RMS in g, by motor command", rows, [1.7, 1.2, 1.2, 1.2, 1.2], "demo_live/twin_v2_export.json")
NOTE("The fit data has no no-load, motor-off run. For that condition the live twin uses the average of the motor-off entries.")
TABLE("Tolerances (1 unit of z)", [
    ["Channel", "Before daily zero", "After daily zero", "How it was estimated"],
    ["Left load cell (counts)", f"{twin['tolerance']['left']:,.0f}", f"{twin['tolerance_tared']['left']:,.0f}", "RMS difference between sessions for the same condition"],
    ["Right load cell (counts)", f"{twin['tolerance']['right']:,.0f}", f"{twin['tolerance_tared']['right']:,.0f}", "Same"],
    ["Acceleration (g)", f"{twin['tolerance']['accel']:.5f}", f"{twin['tolerance_tared']['accel']:.5f}", "Leave-one-run-out standard deviation"],
], [1.8, 1.1, 1.1, 2.5], "twin_v2_export.json; export_twin.py")
P("The load-cell tolerance rests on only six position-and-load conditions measured in two sessions. The daily zero measures the "
  "empty bridge for 30 s (at least 8 packets) and shifts the expected load-cell values. It is refused during an attack, with a "
  "load selected, or more than 3 tolerances from the twin's empty-bridge level.")
H(2, "5.4 Candidate detectors")
TABLE("Detectors compared on the Fall spoofing data", [
    ["Detector", "How it scores", "Uses attack labels"],
    ["Range check", "Outside the minimum or maximum of clean data", "No"],
    ["Packet z > 3", "One packet more than 3 standard deviations from the clean mean", "No"],
    ["Window-mean z", "Mean of the last W packets in standard errors", "No"],
    ["Isolation Forest", "300 trees on mean and standard deviation of temperature and humidity per window", "No"],
    ["Autoencoder", "4-8-2-8-4 network (scikit-learn); reconstruction error", "No"],
    ["Shallow MLP", "4, or 16 and 8, hidden units on residual window features; L2 weight decay, early stopping", "Yes"],
], [1.4, 4.0, 1.1], "Week 4 to 6 reports")
H(2, "5.5 Selected rule and thresholds (temperature and humidity)")
CODE("z_W = (mean of last W packets - expected) / (tolerance / sqrt(W))\nflag when max over channels of |z_W| exceeds the threshold; one decision per W packets")
P("Expected values and tolerances come from 188 clean packets: temperature 24.95 C with tolerance 0.51 C, humidity 47.39 %RH "
  "with tolerance 1.51 %RH. With no attack, and assuming independent, roughly normal noise, z_W is approximately normal with "
  "variance 1 + W/n, where n = 188 accounts for error in the learned baseline. The threshold T is chosen so that the expected "
  "number of false alarms per day, P(|z| > T) times decisions per day, split equally between the two windows, meets a budget.")
TABLE("Operating thresholds (provisional)", [
    ["Tier", "Budget (proposed)", "W = 10", "W = 50"],
    ["Advisory: investigate", "1 false alarm per day", "4.60", "4.64"],
    ["Alarm: act", "1 false alarm per 30 days", "5.29", "5.46"],
], [2.0, 2.2, 1.1, 1.2], "Week7_Selected_Configuration.json")
P("The thresholds assume one packet every 257 ms, the rate in the Fall data. False alarms per day scale with packet rate. "
  "The budgets have not been approved by the advisor or an agency.")
H(2, "5.6 Live monitor layers")
P("The live monitor combines packet checks with a per-channel version of the twin rule:")
TABLE("Live detection layers and parameters", [
    ["Layer", "Rule as implemented"],
    ["Encryption / tag", "Reject if the format is wrong, the key id is unknown, the key belongs to another device, or the HMAC does not match"],
    ["Receiver freshness", "Same boot: sequence and board time must increase. Replaced boots are refused. Gap over 30 s is stale. A different packet format is refused once a stream is authenticated"],
    ["Digital twin residual", "Packet suspicious if |z| > 3.2; alert after 2 in a row. Also an advisory when |mean of last 10 z| x sqrt(10) > 4.6"],
    ["Baseline check (temperature)", "Baseline from the first 15 packets per probe; tolerance not below 0.51 C"],
    ["Load-freeze detector", "8 identical consecutive values on a load or acceleration channel"],
    ["Sensor-fault check", "Value zero or below, or acceleration below 0.0003 g"],
    ["Field check", "A reading that used to arrive is missing or not a number"],
    ["Payload history", "A reduced sensor tuple repeats one of the last 200 accepted"],
    ["Arrival timing", "Learn the board-to-laptop time offset from 15 packets; alert when later by more than 0.5 s on 2 packets in a row"],
    ["Packet loss", "20% or more missing over the last 20 packets"],
], [1.7, 4.8], "demo_live/live_server.py")
NOTE("Important limitation: the 4.6 window threshold was derived in Week 7 for temperature and humidity noise. The live "
     "monitor reuses it for the load cells, the accelerometer and temperature without a separate derivation. The load-cell "
     "tolerance describes session-to-session offset, which does not average out over a window, so the stated false-alarm "
     "budget does not apply to these channels. In practice, a steady load-cell offset above about 1.46 tolerances "
     "(4.6 divided by the square root of 10) raises an advisory.")
H(2, "5.7 Pseudocode and worked example")
CODE("""for each message:
    if format or signature invalid:        reject (Encryption / tag)
    if not newer than accepted state:      reject (Receiver freshness)
    values = reduce(batch)                 # medians, dynamic RMS, 3 temperatures
    for each channel:
        z = (value - expected) / tolerance
        suspicious = |z| > 3.2 or frozen or fault or missing
    alert if suspicious twice in a row, or |mean(last 10 z)| * sqrt(10) > 4.6
    also check payload history, arrival offset, packet loss
    publish verdict, layer names and scores to the dashboard""")
obs = 325069
zl = (obs - twin["zero_nominal"]["left"]) / twin["tolerance"]["left"]
P(f"Worked example with the sample record of Section 3.3. The condition is no load and the day's zero was not yet set. The left "
  f"expected value is {twin['zero_nominal']['left']:,.0f} counts, so z = (325,069 - {twin['zero_nominal']['left']:,.0f}) / "
  f"{twin['tolerance']['left']:,.0f} = {zl:.2f}, which matches z_left = 0.70 in the log. Neither rule fires. A second case "
  "from the same day: after the load cells were taped, and before re-zeroing, both cells sat about 1.45 tolerances high. One "
  "packet looks ordinary, but 1.45 x 3.16 = 4.6, so the window advisory fired until the bridge was zeroed again.")
H(2, "5.8 Source code and model assets")
TABLE("Module map", [
    ["File (under Research/)", "Function"],
    ["Week3_FeatureExtractor.py", "DigitalTwinV2, FeatureExtractorV2, data loading, exclusions, thermal coefficients"],
    ["Week4_BaselineDetectors.py, Week4b_FallDataBaselines.py", "Rule and threshold baselines"],
    ["Week5_UnsupervisedModels.py, Week6_NeuralModels.py", "Window features, splits, models, latency"],
    ["Week7_DetectionStack.py, Week7_Selected_Configuration.json", "Threshold model and selected configuration"],
    ["Week8_Explainability.py, Week9_Survivability.py", "Explanations; coverage and time to detection"],
    ["demo_live/dtbatch.py", "Packet format, signing, verification, reduction"],
    ["demo_live/mitm_relay.py", "Attack relay"],
    ["demo_live/live_server.py, twin.py, twin_v2_export.json", "Monitor, web server, frozen twin"],
    ["demo_live/dashboard/index.template.html", "Dashboard"],
    ["demo_live/sim_bridge.py, replay_node.py", "Stand-in rig; recorded-run player"],
], [3.1, 3.4], "repository")
P("Models are stored as joblib files in models/ (Week 5 and Week 6). The selected rule needs no model file.")

# ============================================================================================ 6
H(1, "Chapter 6. Experiments, Validation and Robustness")
P("Each experiment uses the record template of the guidelines. Runtime figures are on the monitoring computer in Chapter 2.")

H(2, "6.1 Crypto-verdict baseline on the Spring log (Weeks 1 and 2)")
RECORD("E1, crypto-verdict rule",
       objective="Establish what the existing cryptographic checks already catch.",
       setup="Offline analysis of the 440-packet Spring log.",
       conditions="Four attack classes: corrupted, dropped, noise injected, malformed.",
       procedure="Flag a packet when the logged receiver verdict is REJECTED or SKIPPED; compare with the label.",
       data="Spring packet log; Week2_Baseline_Predictions.csv.",
       processing="Binary labels: normal against attacked.",
       results="Accuracy 100%, recall 100%, false-alarm rate 0%.",
       interpretation="The result is saturated: every attack in this log fails cryptography or never arrives, and the rule reads the receiver's verdict. It says nothing about attacks that pass cryptography. The log is described as synthetic.",
       reproduction="Week2_BaselineDetector.ipynb.")

H(2, "6.2 Twin accuracy on a held-out day (Week 3, extended for this report)")
rows = [["Fit day, test day", "Cell", "n", "MAE (counts)", "RMSE (counts)", "Mean error", "Median abs. error"]]
for _, r in held.iterrows():
    rows.append([f"{r.train_day}, {r.test_day}", r.cell, str(int(r.n)), f"{r.mae:,.0f}", f"{r.rmse:,.0f}", f"{r.bias:+,.0f}", f"{r.median_abs_pct:.1f}%"])
TABLE("Held-out day errors, loaded runs at 0.5 and 1.0 kg", rows, [1.3, 0.55, 0.4, 1.0, 1.05, 1.0, 1.2], "results/twin_heldout_metrics.csv")
rows = [["Channel", "n", "MAE", "RMSE"]]
for _, r in insample.iterrows():
    f = (lambda v: f"{v:.4f} g") if r.cell == "accel" else (lambda v: f"{v:,.0f} counts")
    rows.append([r.cell, str(int(r.n)), f(r.mae), f(r.rmse)])
TABLE("In-sample errors on the 110 fit runs (not an independent validation)", rows, [1.6, 0.8, 2.0, 2.1], "results/twin_insample_metrics.csv")
FIG("CpE2_Final_Report/figures/report_twin_heldout.png", "Measured against predicted load-cell reading when the twin is fit on one day and tested on the other.", "scripts/report_analysis.py")
FIG("figures/Week3_Twin_Expected_vs_Runs.png", "Published twin with a band of two tolerances against its fit runs; gray crosses are the 9/11 session.", "Week3_FeatureEngineering_TwinReferenced.ipynb")
RECORD("E2, held-out day",
       objective="How far is the twin from measurements taken on a day it was not fit on?",
       setup="Twin v2 lookup refit on one day's runs only.",
       conditions="0.5 and 1.0 kg at three positions. 0.25 kg was measured only on 9/25 and no-load only on 9/18, so they are not scored.",
       procedure="Fit on 9/18 and score 9/25; repeat in the other direction.",
       data="ME2_master_features.csv, 110 fit runs.",
       processing="Exclusions of Section 4.1; no daily zero applied; temperature correction off.",
       results="See the two tables and the held-out figure above. Every held-out load-cell run was within two published tolerances.",
       interpretation="The right cell has a bias of about 30,000 counts whose sign flips with direction, so the two days differ by a roughly constant offset. The 'within two tolerances' statement is not independent, because the published tolerance was estimated from these same two days. The MAE and RMSE are held out. Acceleration was not scored held out because the two days share few motor-command conditions; its error above is in-sample.",
       reproduction="scripts/report_analysis.py.")
P("On the healthy fit runs, 2 of 110 (1.8%) exceed 3 tolerances on any channel, both on acceleration; this is in-sample. All "
  "80 runs of the 9/11 session are flagged on the load cells, as expected for a setup on a different zero. The 0.25 kg level "
  "reads like roughly 0.12 to 0.15 kg when compared with the line through the other levels; the cause is unknown.")

H(2, "6.3 Temperature correction on the 10/9 runs")
FIG("CpE2_Final_Report/figures/report_temperature_correction.png", "Right-cell error of six no-load runs on 10/9, with and without the temperature term. Dashed lines mark two tolerances.", "scripts/report_analysis.py")
w = tcorr[tcorr.correction == "without"].z
c = tcorr[tcorr.correction == "with"].z
RECORD("E3, temperature correction",
       objective="Does the right-cell temperature term reduce error under a benign temperature change?",
       setup="Published twin with and without the term.",
       conditions="Six no-load runs on 10/9; right-side temperature about 29 to 30 C against a reference of 22.8 C.",
       procedure="Compute expected right-cell counts both ways and divide the error by the published tolerance.",
       data="10/9 runs (never used to fit the tables or the coefficient); two ME-2 thermal-transient recordings for k.",
       processing=f"k is the mean slope of the two recordings ({S['thermal_runs'][0]['slope_right']:,.0f} and {S['thermal_runs'][1]['slope_right']:,.0f} counts per C; correlations {S['thermal_runs'][0]['corr_right']:.2f} and {S['thermal_runs'][1]['corr_right']:.2f}).",
       results=f"Without the term z ranged {w.min():.2f} to {w.max():.2f}; with it, {c.min():.2f} to {c.max():.2f}.",
       interpretation="The term removes a little over half of the offset. About one tolerance remains unexplained; cable routing is a possible cause that has not been tested. The coefficient is provisional: one of the two source recordings has a weak correlation, and their recording conditions are not documented in CpE-2 files.",
       reproduction="scripts/report_analysis.py.")

H(2, "6.4 Rule and threshold baselines (Week 4)")
TABLE("Fall static spoofing: 7,856 packets; all signatures valid", [
    ["Detector", "False-alarm rate", "Recall", "Balanced accuracy"],
    ["Crypto verdict", "0.0%", "0.0%", "50.0%"], ["Timing, 3000 +/- 750 ms", "100.0%", "100.0%", "50.0%"],
    ["Range check", "0.0%", "43.7%", "71.8%"], ["Packet z > 3", "0.0%", "23.8%", "61.9%"],
    ["Window-mean z, W = 10", "0.0%", "62.7%", "81.4%"], ["Window-mean z, W = 50", "0.0%", "79.7%", "89.9%"],
    ["Window-mean z, W = 200", "0.0%", "98.8%", "99.4%"],
], [2.6, 1.3, 1.2, 1.4], "Week4b_FallData_Metrics.csv")
TABLE("Spring log: attacks that fail cryptography", [
    ["Detector", "Accuracy", "Recall", "False-alarm rate"],
    ["Always normal", "65.7%", "0.0%", "0.0%"], ["Crypto verdict", "100.0%", "100.0%", "0.0%"], ["Payload validity", "100.0%", "100.0%", "0.0%"],
    ["Missing sequence or timestamp", "81.6%", "46.4%", "0.0%"], ["Continuity, live view", "65.7%", "0.0%", "0.0%"], ["Timing robust z-score", "65.7%", "0.0%", "0.0%"],
], [2.6, 1.3, 1.2, 1.4], "Week4_Baseline_Metrics_Spring.csv")
RECORD("E4, baselines",
       objective="Set the simple baselines that learned models must beat.",
       setup="Ten rule and threshold detectors, offline.",
       conditions="Fall: spoofed temperature or humidity. Spring: four classes that fail cryptography.",
       procedure="Fit clean statistics, apply each rule, compute recall, false-alarm rate and balanced accuracy.",
       data="Fall_CpE1_W04_StaticSpoofing.csv; Spring log.",
       processing="HMACs recomputed for all Fall packets.",
       results="Cryptography detects none of the Fall attacks. Averaging over a window raises recall from 23.8% (single packet) to 98.8% (200 packets).",
       interpretation="Plain accuracy misleads on the Fall data because 91% of packets are attacked. The 0% false-alarm rates come from a clean session that partly repeats the fitting values. The 750 ms timing rule, made for 3000 ms packets, flags every Fall packet and does not transfer.",
       reproduction="Week4_Baseline_Models.ipynb and Week4b_FallData_Baselines.ipynb.")

H(2, "6.5 Unsupervised models (Week 5)")
TABLE("Test results at the threshold tuned for at most 2% false alarms", [
    ["Model", "W", "Test false-alarm rate", "Test recall (15 conditions)", "AUC"],
    ["Isolation Forest", "10", "8.1%", "42.0%", "0.80"], ["Autoencoder", "10", "2.7%", "61.5%", "0.84"],
    ["Isolation Forest", "30", "0.0%", "21.5%", "0.84"], ["Autoencoder", "30", "0.0%", "72.3%", "0.91"],
    ["Isolation Forest", "50", "0.0%", "9.6%", "0.74"], ["Autoencoder", "50", "0.0%", "86.5%", "0.96"],
], [1.8, 0.5, 1.4, 1.9, 0.9], "results/Week5_Test_Metrics.csv")
FIG("results/Week5_ROC.png", "ROC curves on unseen test windows.", "Week5_Unsupervised_Models.ipynb")
FIG("results/Week5_Recall_By_Condition.png", "Recall by attack condition.", "Week5_Unsupervised_Models.ipynb")
FIG("results/Week5_Detection_Latency.png", "Median time from attack onset to first alarm, with the share of onsets detected.", "Week5_Unsupervised_Models.ipynb")
RECORD("E5, unsupervised detection",
       objective="Detect attacks without training on attack labels.",
       setup="Isolation Forest and autoencoder on window mean and standard deviation of temperature and humidity.",
       conditions="Windows of 10, 30 and 50 packets; 15 attack conditions.",
       procedure="Train on 188 clean packets; set each threshold on the tuning block using only one temperature attack family; apply unchanged to the test block; splice attacks into clean streams to time detection.",
       data="Fall dataset, split by sequence range.",
       processing="Leakage correction of Section 4.1. An alarm counts for latency only if the unspliced clean stream is quiet at the same window.",
       results="See the table and the three figures above. Humidity offsets and +0.8 C are mostly caught within about 3 s; the +0.1 C offset is caught rarely (recall 1 to 59%).",
       interpretation="The autoencoder is about equal to the Week 4 window rule and the Isolation Forest is worse. Each split holds only 2 to 12 non-overlapping windows, so a 0% false-alarm rate is not evidence of a very low rate.",
       reproduction="Week5_Unsupervised_Models.ipynb.")

H(2, "6.6 Lightweight neural models (Week 6)")
TABLE("Comparison on the same unseen test windows", [
    ["Model", "Attack labels", "AUC W=10", "AUC W=30", "AUC W=50", "Test FAR W=10/30/50"],
    ["Window-mean z", "No", "0.863", "0.915", "0.979", "1.8 / 12.1 / 14.1%"],
    ["Autoencoder", "No", "0.836", "0.914", "0.962", "2.7 / 0.0 / 0.0%"],
    ["Shallow MLP", "Yes", "0.829", "0.906", "0.940", "9.0 / 15.4 / 14.1%"],
    ["Isolation Forest", "No", "0.801", "0.839", "0.735", "8.1 / 0.0 / 0.0%"],
], [1.4, 0.85, 0.8, 0.8, 0.8, 1.85], "results/Week6_Comparison.csv")
FIG("results/Week6_ROC_Comparison.png", "ROC comparison including the shallow MLP.", "Week6_Neural_Models.ipynb")
FIG("results/Week6_Training_Curves.png", "Training and tuning loss of the selected networks.", "Week6_Neural_Models.ipynb")
TABLE("Recall on humidity attacks when attacks seen in training were temperature only", [
    ["Model", "W = 10", "W = 30", "W = 50"], ["Autoencoder (no attacks seen)", "86.5%", "100.0%", "100.0%"],
    ["Window-mean z (no attacks seen)", "98.2%", "100.0%", "100.0%"], ["Isolation Forest (no attacks seen)", "59.9%", "36.6%", "22.3%"],
    ["Shallow MLP", "10.5%", "66.7%", "33.3%"],
], [3.0, 1.1, 1.1, 1.3], "results/Week6_UnseenChannel.csv")
RECORD("E6, neural models",
       objective="Improve accuracy with compact networks without overfitting.",
       setup="MLP classifiers on twin-referenced residual windows. The twin for temperature and humidity is a constant clean baseline.",
       conditions="Same splits as E5.",
       procedure="Choose size and weight decay on the tuning block by AUC; test block not used for selection; compare on identical test windows.",
       data="Fall dataset.",
       processing="Balanced clean and attacked training windows; early stopping.",
       results="MLPs trail the window rule and autoencoder by 0.01 to 0.04 AUC. At W = 50, raising weight decay from 0.001 to 1.0 cut the train-test AUC gap from 0.12 to 0.06. MLPs trained on temperature attacks reached only 10 to 67% recall on humidity.",
       interpretation="Residual inputs gave the same AUC as raw inputs, because nothing in the clean packets predicts temperature or humidity (all correlations below 0.06). The mechanical twin does not cover these two channels, so this experiment does not test the value of the load-cell twin.",
       reproduction="Week6_Neural_Models.ipynb.")

H(2, "6.7 Model selection and thresholds (Week 7)")
FIG("results/Week7_Tradeoff_Curves.png", "Probability that one decision flags a persistent offset, against the false-alarm budget.", "Week7_Model_Selection.ipynb")
TABLE("Smallest offset flagged 90% of the time, W = 10 / W = 50", [
    ["False-alarm budget", "Threshold", "Temperature (C)", "Humidity (%RH)"],
    ["1 per hour", "3.85 / 3.74", "0.83 / 0.37", "2.5 / 1.1"], ["1 per day", "4.60 / 4.64", "0.95 / 0.44", "2.8 / 1.3"],
    ["1 per week", "5.01 / 5.12", "1.02 / 0.47", "3.0 / 1.4"], ["1 per 30 days", "5.29 / 5.46", "1.06 / 0.50", "3.2 / 1.5"],
], [1.8, 1.5, 1.6, 1.6], "results/Week7_Tradeoff_Table.csv")
RECORD("E7, selection and thresholds",
       objective="Select one detector and justify its operating points.",
       setup="Window-mean residual z-rule at W = 10 and W = 50.",
       conditions="Assumed packet interval 257 ms.",
       procedure="Rank candidates by threshold-free AUC; derive thresholds from alarm budgets; check the noise model against 231, 211 and 191 unseen overlapping windows (24, 8 and 4 independent).",
       data="Fall dataset.",
       processing="Closed-form false-alarm rate with the 1 + W/n baseline margin.",
       results="Observed share of clean windows flagged at z of 2, 2.5 and 3 ranged from 0 to 17% against 0.5 to 15% predicted. At the Advisory tier, W = 50 flagged every +0.8 C and humidity offset of 2 %RH or more, 31% of 0.3 C offsets (both directions pooled; 34% predicted) and no 0.1 C offset.",
       interpretation="The thresholds of 4.6 to 5.5 lie far in the tail, where the available data cannot confirm the model. Independence of real sensor noise is unproven. The earlier 2% per-window tuning target would mean about 134 false alarms per day at W = 50 and 672 at W = 10. A 1 s detection target is met only for large offsets.",
       reproduction="Week7_Model_Selection.ipynb.")

H(2, "6.8 Explainability (Week 8)")
FIG("figures/Week8_Residual_Plots.png", "Per-packet residuals and the 50-packet statistic. A 0.8 C offset is hard to see per packet and clear in the average.", "Week8_Explainability.py")
FIG("figures/Week8_PerSensor_Breakdown.png", "Share of test windows flagged, by attacked sensor and condition.", "Week8_Explainability.py")
FIG("figures/Week8_Feature_Importance.png", "What each model responds to.", "Week8_Explainability.py")
FIG("figures/Week8_Twin_PerSensor.png", "Distance from the ME-2 twin per sensor, by run group.", "Week8_Explainability.py")
RECORD("E8, explainability",
       objective="Show why an alert fired and which sensor caused it.",
       setup="Residual plots, per-sensor breakdown, permutation importance.",
       conditions="15 attack conditions and clean windows; ME-2 run groups.",
       procedure="Identify the channel with the larger statistic in each flagged window; shuffle inputs to measure importance.",
       data="Fall dataset; ME-2 runs.",
       processing="Advisory and Alarm thresholds of Section 5.5.",
       results="No clean window flagged (0 of 182 test windows, which overlap). In every flagged window the named sensor was the attacked one. At W = 50, humidity offsets of 2 %RH or more and +0.8 C were caught in every window; +0.3 C in 69% and -0.3 C in none; 0.1 C never. At W = 10, +2 %RH was caught in about 36% of windows. Shuffling window means cost the MLP 0.19 to 0.35 AUC; shuffling spreads cost nothing.",
       interpretation="The learned models rely on the same quantity as the simple rule. The up-down asymmetry at 0.3 C is most likely because the clean test windows sit slightly above the learned mean. The ME team's confirmation of the physical statements is still pending.",
       reproduction="Week8_Explainability.py.")

H(2, "6.9 Survivability measurement (Week 9, simulated)")
P("Five channels are watched: left load cell, accelerometer, right load cell, temperature and humidity. At each packet a "
  "channel is healthy (not attacked, not flagged), false alarm (not attacked, flagged), degraded (attacked and flagged) or "
  "failed (attacked and not flagged).")
TABLE("Survivability metrics (definitions proposed, pending advisor approval)", [
    ["Metric", "Definition", "Target"],
    ["True coverage", "Healthy channels / 5", "At least 80% under a single-channel attack"],
    ["Visible coverage", "Channels not flagged / 5", "Equal to true coverage"],
    ["Silent-failure gap", "Visible minus true coverage (failed channels / 5)", "0 after detection"],
    ["Time to detection", "Packets from first attacked packet to first flag", "No target given; 10 s used as placeholder"],
    ["Detection rate", "Attacked channels flagged at least once", "100%"],
    ["False-alarm share", "False-alarm channel-packets / clean channel-packets", "Near 0"],
], [1.5, 3.2, 1.8], "Week 9 definitions")
rows = [list(W9.columns)]
cols = list(W9.columns)


def fmt(col, v):
    if pd.isna(v):
        return "-"
    if isinstance(v, float):
        return f"{v:.2f}".rstrip("0").rstrip(".")
    return str(v)


W9R = [["Scenario (15 seeded runs each)", "Detected", "TTD (packets)", "Min. true coverage", "Failed share", "Meets 80%"],
       ["Clean", "-", "-", "100%", "-", "yes"], ["Load cell R +150,000 counts", "100%", "1.0", "80%", "2%", "yes"],
       ["Load cell L +50,000 counts", "100%", "1.1", "80%", "2%", "yes"], ["Temperature +0.8 C", "100%", "6.9", "80%", "12%", "yes"],
       ["Humidity +4 %RH", "100%", "5.0", "80%", "8%", "yes"], ["Accelerometer +0.01 g", "100%", "1.0", "80%", "2%", "yes"],
       ["Freeze load cells and accelerometer", "100%", "8.0", "40%", "13%", "no"], ["Load cell R reads 0", "100%", "0.0", "80%", "0%", "yes"],
       ["Accelerometer reads 0", "100%", "1.0", "80%", "2%", "yes"], ["Load cell R field missing", "100%", "1.0", "80%", "2%", "yes"],
       ["Two channels spoofed", "100%", "1.0", "60%", "2%", "no"], ["Three channels spoofed", "67%", "1.0", "40%", "34%", "no"],
       ["Replay of authentic old packets", "100%", "0.0", "0%", "50%", "no"]]
TABLE("Simulated survivability results", W9R, [2.35, 0.75, 0.8, 1.0, 0.8, 0.8], "results/Week9_Survivability_Scenarios.csv")
TABLE("Smallest right load-cell offset detected (simulated)", [
    ["Offset (tolerances)", "Offset (counts)", "Detected", "TTD (packets)", "Failed share"],
    ["1", "35,238", "0%", "never", "100%"], ["2", "70,476", "100%", "6.9", "12%"], ["3", "105,714", "100%", "4.0", "7%"],
    ["4", "140,952", "100%", "1.0", "2%"], ["6 and 10", "211,428 and 352,380", "100%", "1.0", "2%"],
], [1.4, 1.7, 1.0, 1.2, 1.2], "results/Week9_Survivability_DetectionSweep.csv")
FIG("figures/Week9_Coverage_Timelines.png", "True (solid) and visible (dashed) coverage in four simulated scenarios; red line is 80%.", "Week9_Survivability.py", width=5.2)
RECORD("E9, survivability",
       objective="Quantify how much monitoring survives an attack or sensor loss and how fast it is noticed.",
       setup="The live monitor driven by a simulated rig with the legacy single-value packet format.",
       conditions="Attack from packet 40 of 100; 15 random seeds; 3 s packet interval assumed.",
       procedure="Record per packet which channels are attacked and which are flagged; compute the metrics.",
       data="Generated by the script.",
       processing="A rejected packet counts as flagged on all channels.",
       results="Single-channel cases stayed at or above 80% minimum true coverage once detected. Attacks on two or more channels fell to 60% or lower even when every channel was detected.",
       interpretation="With five equally weighted channels, losing two necessarily breaks the 80% target, so that limit belongs to the metric and design. These are simulated results. A silent-sensor weakness found here (0% detection) was fixed and re-measured. A delayed replay, where blocked packets are later replayed in order, is accepted after about 30 packets and remains open. Coverage was not computed on the live board data.",
       reproduction="python Week9_Survivability.py.")

H(2, "6.10 Software tests of the live pipeline")
RECORD("E10, automated tests",
       objective="Check packet verification, freshness rules, source filtering and attack handling.",
       setup="test_dt_unit.py (no broker) and test_pipeline.py (broker, relay, server, replay player and stand-in rig).",
       conditions="Simulated and recorded data.",
       procedure="Run both suites.",
       data="Generated and recorded ME-2 runs.",
       processing="None.",
       results="Run on 29 November 2026: 41 of 41 and 46 of 46 checks passed.",
       interpretation="The tests show the code behaves as specified on test inputs. They do not measure detection performance on the physical bridge.",
       reproduction="verification/test_output.txt.")

H(2, "6.11 Live board: first contact")
RECORD("E11, first contact",
       objective="Does the real board's traffic verify and score cleanly?",
       setup="CC3220SF to laptop over a phone hotspot, plain MQTT, relay in pass mode.",
       conditions="Empty bridge, motor off, daily zero not yet set.",
       procedure="Analyze all packets before the first attack button.",
       data="session_20261102_104717.csv.",
       processing="None.",
       results=f"{fc['packets']} packets; {fc['normal']} normal; {fc['rows_with_any_alert']} with an alert; {fc['missing_sequence_numbers']} missing sequence numbers. Arrival interval median {fc['interval_median_s']:.2f} s, 95th percentile {fc['interval_p95_s']:.2f} s, maximum {fc['interval_max_s']:.2f} s.",
       interpretation="The signing key, packet format and reduction work with the real board. One packet was marked suspicious without raising an alert. Five minutes does not establish a false-alarm rate.",
       reproduction="scripts/report_analysis.py.")
rows = [["Session log", "Packets", "Signature failures", "Failures while relay passed through"]]
for _, r in sig.iterrows():
    rows.append([r.file.replace("session_", "").replace(".csv", ""), f"{int(r.rows):,}", str(int(r.signature_failures)), str(int(r.failures_while_pass))])
rows.append(["All", f"{int(sig.rows.sum()):,}", str(int(sig.signature_failures.sum())), str(int(sig.failures_while_pass.sum()))])
TABLE("Signature failures in the 2 November logs", rows, [2.2, 1.0, 1.4, 1.9], "results/live_signature_failures.csv")
P("All signature failures occurred while the tamper attack was active.")

H(2, "6.12 Live board: ten attack modes")
mode_names = {"offset": "Spoof load cell R (+150,000)", "freeze": "Freeze sensors", "replay": "Replay old data", "drop": "Drop (about 40%)",
              "tamper": "Tamper (about half)", "scale": "Calibration error R (x1.3)", "freshreplay": "Replay, fresh header",
              "delay": "Delay (2 s)", "burst": "Burst delay (3 s)", "fault": "Load-cell R reads 0"}
rows = [["Start", "Attack", "Packets", "Intended layer", "Packets flagged by it", "First flag at packet"]]
for _, r in segs.iterrows():
    rows.append([r.start, mode_names[r["mode"]], str(int(r.packets)), r.intended_layer, str(int(r.packets_flagged_by_layer)), str(int(r.first_flag_packet))])
TABLE("Attack segments in the 12:23 to 13:07 session (real board packets, attacks injected by the relay)", rows, [0.7, 1.6, 0.6, 1.75, 0.95, 0.9], "results/live_attack_segments.csv")
FIG("CpE2_Final_Report/figures/report_live_run.png", "Scores during the live run. Orange shading marks active attack buttons; dashed lines mark |z| = 3.2.", "scripts/report_analysis.py")
rows = [["Channel", "Packets", "|z| > 3.2", "Window value > 4.6", "Median z", "99th percentile |z|"]]
for _, r in fa.iterrows():
    rows.append([r.channel, f"{int(r.packets):,}", str(int(r["single_packet_over_3.2"])), str(int(r["window_over_4.6"])), f"{r.median_z:+.2f}", f"{r.p99_abs_z:.2f}"])
TABLE("Honest traffic from 12:29 to 12:46, after zeroing and before the first attack", rows, [1.4, 0.8, 0.8, 1.35, 0.85, 1.3], "results/live_honest_by_channel.csv")
RECORD("E12, live attack run",
       objective="Is each attack mode flagged by the intended layer on real board data, and how often does honest traffic alert?",
       setup="As E11. The relay holds the board's signing key.",
       conditions=f"Empty bridge. Room temperature fell during the honest window (first and last 30 packets: {hw['temp_start_C']:.1f} and {hw['temp_end_C']:.1f} C).",
       procedure="Zero the bridge; press each attack button in turn. For each segment record the first packet on which the intended layer fired. Measure honest alerts in the window after the zero and before the first attack.",
       data="session_20261102_122316.csv, 2,582 packets.",
       processing="Honest window chosen by time (12:29 to 12:46). Later periods, when the operator changed the load setting without a verified mass, are excluded.",
       results=f"The intended layer fired on all 10 modes (11 segments; offset was pressed twice), first on packets 1 to 9. Honest window: {hw['packets']:,} packets, all signatures valid and accepted; {hw['rows_with_any_alert']} carried an alert ({hw['twin_layer_rows']} twin-residual, {hw['baseline_layer_rows']} temperature-baseline, {hw['arrival_layer_rows']} arrival-timing).",
       interpretation="This is one session, with the attacks created by the author's own relay and the layer expected for each defined in advance by the design. It shows the mechanisms work on real packets; it is not a measured detection rate. Attacks after 12:49 ran back to back, so most segments had no honest gap before them, and alerts can carry over. For burst, the preceding segment was the delay attack, which fires the same layer. Tamper alters about half the packets and 18 of 38 were rejected; the number actually altered was not logged. Fresh-header replay was flagged on only 5 of 38 packets. A likely but untested reason is that the relay's replay pool included packets that the monitor had never accepted. The drop alert is an advisory about missing sequence numbers and cannot say why packets are missing.",
       reproduction="scripts/report_analysis.py.")
H(3, "Honest alerts: what they show")
BL("Load cells: no honest packet exceeded either rule after zeroing. The largest 99th percentile |z| was 0.29.",
   "Accelerometer: 86 packets exceeded |z| of 3.2, in bursts. Physical disturbance of the bench is a plausible cause but was not logged or verified. The accelerometer threshold needs real quiet and disturbed captures.",
   "Temperature: the room cooled by about 2 C and the fixed 15-packet baseline did not follow. The advisories are the baseline check doing what it was written to do, but they are false alarms with respect to attacks. The baseline needs drift handling or periodic relearning.",
   f"Overall, {100 * hw['rows_with_any_alert'] / hw['packets']:.0f}% of honest packets in this window carried an alert. This is far above the project's 2% false-alarm target.")

H(2, "6.13 Summary of measured performance")
TABLE("What is established and on which kind of data", [
    ["Claim", "Value", "Evidence type"],
    ["Cryptography detects spoofing with a valid signature", "0% recall", "Recorded CpE-1 dataset"],
    ["Selected rule, AUC at W = 10 / 30 / 50", "0.863 / 0.915 / 0.979", "CpE-1 dataset; clean values pseudo-random"],
    ["Twin held-out median error, left / right", "1.6-2.1% / 2.8-3.0%", "ME-2 hardware data"],
    ["Temperature term on 10/9 right cell", "about 2.2 to about 1.0 tolerances", "ME-2 hardware data"],
    ["Intended layer fired on attack modes", "10 of 10, one session", "Live board, injected attacks"],
    ["Honest packets with an alert", f"{hw['rows_with_any_alert']} of {hw['packets']:,}", "Live board"],
    ["Over 95% end-to-end accuracy on the rig", "Not evaluated", "Not performed"],
    ["Dashboard end-to-end latency", "Not measured", "Not performed"],
], [3.0, 1.9, 1.6], "Chapter 6")
H(2, "6.14 Worked reproduction case")
P("Input: demo_live/logs/session_20261102_122316.csv. Command (from the Research folder):")
CODE("python CpE2_Final_Report/scripts/report_analysis.py --research \"$PWD\" --out \"$PWD/CpE2_Final_Report\"")
P("Expected output: results/live_attack_segments.csv with 11 rows matching the attack table of Section 6.12, and "
  "figures/report_live_run.png matching the live-run figure.")

# ============================================================================================ 7
H(1, "Chapter 7. Interpretation, Safety Relevance and Survivability")
H(2, "7.1 Meaning of a deviation")
P("A large score means the reading disagrees with the expected value under the entered condition. It can come from a "
  "manipulated value, a failed or loose sensor, a changed mounting, a temperature change, a real load change or a wrong "
  "condition entry. A residual alone establishes neither structural damage nor a cyber compromise. The taped load cells on "
  "2 November are an example: a real physical change produced an alert labeled possible data manipulation, with a valid "
  "signature, until the bridge was zeroed again. The alert wording should be read as a prompt to investigate.")
H(2, "7.2 Relevance to monitoring decisions")
P("Layering narrows the cause. A signature failure points to the transport. A freshness or payload-history flag points to "
  "resent data. A zero or missing reading points to a sensor fault. A twin residual with all packet checks passing means "
  "the data is authentic but implausible. These are aids to an inspection decision. Their effect on maintenance decisions has "
  "not been evaluated; any such use is illustrative.")
H(2, "7.3 Degraded monitoring")
P("If one load cell is lost, the other and the accelerometer remain, but the twin can no longer check how load divides between "
  "the supports. If the accelerometer is lost, vibration cannot be checked. The twin does not predict temperature or humidity; "
  "those use learned baselines. The board has no humidity sensor, so on the real board only four of the five Week 9 channels "
  "exist, and the 80% target must be redefined (losing one of four leaves 75%). Coverage describes which channels are still "
  "trusted. It is not a measure of structural safety.")
H(2, "7.4 Translation to real infrastructure")
P("A laboratory beam with static masses differs from a bridge with moving, unknown loads, long-term aging, wide temperature "
  "swings, several vibration modes and many sensors. The operator-entered test condition has no direct equivalent in service: "
  "load would have to be estimated or the twin conditioned differently. Key management, secure transport and deployment of "
  "sensors would need engineering that this project did not attempt.")

# ============================================================================================ 8
H(1, "Chapter 8. System Integration and Demonstration")
H(2, "8.1 Interface specification")
TABLE("Interfaces", [
    ["Interface", "Topic or endpoint", "Content and owner"],
    ["Board to broker", "bridge/CC3220SF_NODE_01/batch, 1 message per second", "dt-batch packet (CpE-1)"],
    ["Relay to monitor", "cc32xx/monitor", "Same bytes, or altered under attack (CpE-2)"],
    ["Dashboard to relay", "demo/control", "JSON attack mode (CpE-2)"],
    ["Recorded-run control", "demo/replay_ctl and demo/replay_status", "Play and stop; separate device id REPLAY_NODE"],
    ["Twin file", "demo_live/twin_v2_export.json", "Levels, tolerances, accelerometer means, temperature term"],
    ["Dashboard", "HTTP port 8080 and WebSocket /ws", "Verdicts, scores, alerts, CSV export"],
], [1.6, 2.4, 2.5], "demo_live")
H(2, "8.2 Demonstration procedure")
NL("Join the laptop and board to the same 2.4 GHz network. Give the laptop a stable address; the board's broker address must match it.",
   "Run demo_live/run_demo.sh and open http://localhost:8080. Choose Live board, or a recorded ME-2 run, which the page labels RECORDED.",
   "Confirm packets arrive about once per second with HMAC valid.",
   "With the bridge empty and motor off, set the zero (30 s). If a known mass is available, run the mass check.",
   "Press attack buttons one at a time, returning to Honest network for at least 10 packets between them.",
   "Read the layer named in each alert and finish with the scorecard.")
TABLE("Attack modes", [
    ["Button", "Relay action", "Intended layer"],
    ["Spoof load cell R", "Add 150,000 counts and re-sign", "Digital twin residual"],
    ["Calibration error (R)", "Multiply by 1.3 and re-sign", "Digital twin residual (needs the offset to exceed the rule)"],
    ["Freeze sensors", "Repeat the first sample arrays and re-sign", "Load-freeze detector"],
    ["Replay old data", "Resend old messages byte for byte", "Receiver freshness"],
    ["Replay, fresh header", "Old sensor arrays in a current header, re-signed", "Payload history"],
    ["Tamper in transit", "Change one character of about half the messages", "Encryption / tag"],
    ["Drop packets", "Drop about 40%", "Sequence gaps"],
    ["Delay packets / Burst delay", "Hold 2 s each / collect 3 s then release", "Arrival timing"],
    ["Load-cell lead off (fault)", "Set right cell to zero and re-sign (software stand-in)", "Sensor-fault check"],
], [1.8, 2.7, 2.0], "demo_live/mitm_relay.py")
FIG("CpE2_Final_Report/figures/report_dashboard_alert.png", "Alert panel during a spoof on a recorded ME-2 run (publisher REPLAY_NODE).", "scripts/capture_dashboard.py")
FIG("CpE2_Final_Report/figures/report_dashboard_scorecard.png", "Scorecard after that attack, recorded data.", "scripts/capture_dashboard.py")
H(2, "8.3 Integration lessons")
TABLE("Problems met during integration and how they were handled", [
    ["Problem", "Resolution"],
    ["The firmware's format changed from the planned per-packet encrypted values to a signed one-second batch", "Added a dt-batch adapter in the monitor, relay, stand-in rig and replay player"],
    ["A schema label change (1.2) on integration day", "Monitor and relay accept both labels; obtaining the 1.2 specification is open"],
    ["Laptop received no usable IPv4 address from the hotspot", "Manual IPv4 address; board pointed at it. The manual setting must be removed to use other networks"],
    ["Taping the load cells shifted their empty-bridge readings", "Re-zero after any physical change"],
    ["A correctly signed packet in the old format could have reset stream state, and the old format's key is public", "Format is locked to the first authenticated format"],
    ["Readings that were not numbers passed as normal", "Field check treats them as missing data"],
    ["A dashboard button sent an empty control message that stopped the relay", "Relay ignores malformed control messages; regression test added"],
    ["Packets from a recorded run could be confused with live data", "Separate device id, source selector and RECORDED banner"],
], [3.4, 3.1], "demo_live/README_DEMO.md")

# ============================================================================================ 9
H(1, "Chapter 9. Independent Reproduction and Implementation Guide")
H(2, "9.1 Physical rebuild")
P("The mechanical rebuild, wiring, dimensions and safety checks are ME deliverables and are not repeated here. The board "
  "build and flash steps are in FA2026-CpE1/cc3220_wifi_daq/README.md in the shared repository. The pipeline can be exercised "
  "without hardware using the stand-in rig or a recorded run.")
H(2, "9.2 Environment setup")
P("Tested on macOS 26.5.2 with Python 3.14.6 and Mosquitto 2.1.2. Package versions are pinned in "
  "CpE2_Final_Report/requirements.txt. From the report folder:")
CODE("python3 -m venv env\nenv/bin/pip install -r requirements.txt\nbrew install mosquitto")
P("Data: the ME-2 cleaned_data folder from the lab repository must sit at the same relative path under the Research folder. "
  "Packet verification with the real board needs CpE-1's keys.json, obtained privately and placed in demo_live/secrets/. It "
  "is never committed. Without it the tools create a test key.")
H(2, "9.3 Measurement checks")
TABLE("Pass checks for a fresh live session", [
    ["Check", "Pass condition"],
    ["Transport", "About one packet per second, no growing sequence gaps"],
    ["Integrity", "Every pass-through packet reads HMAC valid"],
    ["Zero", "Completes within 30 s; load-cell |z| near 0 afterward"],
    ["Known mass (when available)", "Twin mass estimate within 0.06 kg"],
    ["Quiet baseline", "Record at least 30 minutes untouched and count alerts per channel before demonstrating"],
], [2.2, 4.3], "monitor parameters; live demo plan")
NOTE("The 30-minute quiet capture has not been performed. The longest honest window analyzed here is 17 minutes.")
H(2, "9.4 Execution commands")
CODE("""# from the Research folder
python CpE2_Final_Report/scripts/report_analysis.py --research "$PWD" --out "$PWD/CpE2_Final_Report"
python CpE2_Final_Report/scripts/make_diagrams.py --out CpE2_Final_Report/figures
python Week9_Survivability.py
python Week8_Explainability.py
# weekly notebooks: open and run Week3 to Week7 notebooks in order
cd demo_live && python test_dt_unit.py && python test_pipeline.py
./run_demo.sh --sim          # rehearsal without hardware
python CpE2_Final_Report/scripts/build_report.py""")
H(2, "9.5 Reproduction verification")
P("scripts/reproduce.py copies only listed inputs into an empty folder, regenerates results there and compares every CSV with "
  "the reference (text identical; numbers within 1e-6 relative). On 29 November 2026 all nine compared CSV files matched, "
  "including both Week 9 files originally produced before later monitor changes. Six figures were regenerated, including "
  "the held-out twin figure, the temperature-correction figure, the live-run figure and the coverage timelines. The log with "
  "input hashes and versions is verification/reproduction_log.txt.")
NOTE("This was a clean-folder test in the author's existing Python environment, run on the author's computer with AI "
     "assistance. A fresh package installation and a run by another person have not been performed, and the Week 3 to "
     "Week 8 notebooks and scripts were not rerun in this check.")
H(2, "9.6 Troubleshooting")
TABLE("Likely problems", [
    ["Symptom", "Likely cause and action"],
    ["No packets; broker log shows no board connection", "Wrong broker address, port or Wi-Fi band; board not reflashed after an address change"],
    ["HMAC invalid on every packet", "Key file and flashed firmware come from different key generations"],
    ["Malformed payload on every packet", "Packet schema differs; compare a raw packet with dtbatch.validate"],
    ["Steady load-cell alerts with nothing happening", "Mounting changed or zero not set; zero again"],
    ["Alerts after selecting a load", "The entered condition does not match the bridge"],
    ["Repeated temperature advisories", "Room temperature drifted from the 15-packet baseline; relearn the baseline"],
    ["Nothing arrives and the page says recorded", "Data source set to Recorded; choose Live board"],
    ["Script cannot find ME-2 files", "Run from the Research folder and keep the repository's relative paths"],
    ["Acceleration values differ by a constant factor", "Check counts-to-g scale and sensor axis orientation"],
    ["Model files fail to load", "scikit-learn version differs from the pinned version"],
], [2.6, 3.9], "integration experience")

# ============================================================================================ 10
H(1, "Chapter 10. Discussion, Limitations and Research Opportunities")
H(2, "10.1 Key findings and answers to the research questions")
BL("RQ1. Averaging residuals over a window catches persistent spoofed temperature and humidity offsets that cryptography misses. On this data the simple rule matched or beat the learned models. Offsets of 0.1 C are not detected.",
   "RQ2. On a held-out day the twin's median error was about 2 to 3%. The temperature term reduced the 10/9 right-cell offset by a little more than half.",
   "RQ3. In simulation, single-channel attacks stay at the 80% coverage line, multi-channel attacks do not, and delayed replay can go unnoticed.",
   "RQ4. The real board's packets verified and every attack mode's intended layer fired in one session, but honest alerts were far above target.",
   "RQ5. The report analyses and Week 9 results reproduced in a clean folder. Independent reproduction is still open.")
H(2, "10.2 Limitations")
BL("Clean learning data for the selected rule is 188 pseudo-random packets from one session; independent test windows number 4 to 24.",
   "The attack datasets cover static offsets. Drift, coordinated attacks and independently captured replay or timing attacks were not available. A Week 6 replay file and a CpE-1 twin were offered but not received.",
   "The two detection tracks are not joined: the Fall dataset has temperature and humidity; the mechanical twin has load cells and acceleration. The Week 7 AUC values say nothing about the load-cell twin.",
   "The live window threshold has no false-alarm justification for load cells, accelerometer or temperature (Section 5.6).",
   "The twin covers three positions, four load levels up to 1 kg, one beam and a few sessions. It has no frequency model; frequency columns in the ME-2 master file are empty.",
   "Replayed data that the monitor has never seen can pass the payload-history check.",
   "The monitor reduces each 100-sample batch to medians and one RMS value. Sample-level information, including the new-conversion flags and board diagnostics, is unused.",
   "Attacks were generated by the same author who wrote the detector.",
   "The demo transport was unencrypted and the broker allowed anonymous clients.",
   "Later sessions on 2 November with uncontrolled rig and setting changes, and sessions recorded on 5 November, were not analyzed quantitatively.")
H(2, "10.3 Future study design")
NL("Record 30 to 60 minutes of untouched and of deliberately disturbed data from the real board; set per-channel thresholds from them, and handle temperature drift.",
   "Derive or empirically calibrate a window threshold separately for load cells and accelerometer.",
   "Capture attacks on the real rig from an independently written script, with a ground-truth log, repeated across days; report detection rates with confidence intervals and rescore Week 9 on them.",
   "Check known masses at all positions on the live rig; confirm channel and probe order.",
   "Add a board-time freshness check against delayed replay.",
   "Use sample-level features; add vibration frequency features once ME-2's sweeps are available.",
   "Run over TLS with per-client broker logins, and protect the signing key on the device.",
   "Have another person reproduce the results from a fresh installation.")

# ============================================================================================ 11
H(1, "Chapter 11. Conclusions")
H(2, "11.1 Summary")
P("CpE-2 built residual and timing features, compared rule-based, unsupervised and neural detectors, selected a window-mean "
  "residual z-rule with budget-based thresholds for temperature and humidity, defined survivability metrics, and built a live "
  "pipeline that verifies the board's signed packets, checks them against a digital twin and shows the results while an attack "
  "relay manipulates traffic. On the real board, signatures verified on all untouched packets and each of ten attack modes was "
  "flagged by its intended layer in one session. The same data shows that the live monitor is not yet quiet enough on honest "
  "traffic, mainly because of the accelerometer and temperature drift. The system is a working research prototype with "
  "provisional thresholds, not a validated detector.")
H(2, "11.2 Transferable artifacts")
TABLE("Reusable deliverables", [
    ["Artifact", "Location", "Identifier"],
    ["Selected configuration", "Week7_Selected_Configuration.json", "SHA-256 e6f1420c2457..."],
    ["Frozen live twin", "demo_live/twin_v2_export.json", "SHA-256 a5151ce7f05c..."],
    ["Monitor used for this report", "demo_live/live_server.py", "SHA-256 2607d270a836..."],
    ["Packet adapter", "demo_live/dtbatch.py", "SHA-256 a7a1fef858ab..."],
    ["Live pipeline in the shared repository", "FA2026-CpE2/demo_live on branch main", "commit adc0f26d (1 November, before the dt-batch/1.2 change)"],
    ["Report scripts, results, verification", "CpE2_Final_Report/", "not yet committed"],
], [2.1, 2.5, 1.9], "file hashes, repository")
NOTE("No formal model freeze or persistent identifier (such as a DOI) has been assigned.")

# ============================================================================================ appendices
BREAK()
H(1, "Appendix A. Figure and table inventory")
B.append(("inventory",))
H(1, "Appendix B. Repository layout and data access")
CODE("""Research/
  Week1..Week9 scripts and notebooks, Week7_Selected_Configuration.json
  results/   figures/   models/   outputs/ (weekly reports)
  demo_live/            relay, monitor, dashboard, tests, logs/
  lab-scale-bridge-monitoring/   shared repository clone (ME-2 data)
  CpE2_Final_Report/
    01_report/          this report (Word, PDF) and the figures it uses
    scripts/            analysis, diagrams, screenshots, reproduction, report builder
    results/  figures/  verification/
    README.md  DATA_DICTIONARY.md  requirements.txt""")
P("The shared repository salmanihassan/lab-scale-bridge-monitoring holds the ME-2 data and the CpE-1 firmware. The weekly "
  "scripts, models and live session logs are on the author's computer and are not all in the repository. The signing key file "
  "and broker passwords are access-restricted and are excluded from every deliverable.")
H(1, "Appendix C. Planned but not performed, or not available")
TABLE("Open items", [
    ["Item", "Status", "Reason or next step"],
    ["Survivability coverage on real attack data (Week 10)", "Not performed", "Attack buttons were run live; coverage metrics were not computed on those logs"],
    ["End-to-end accuracy above 95% (Week 12)", "Not evaluated", "No labeled, repeated rig captures"],
    ["Dashboard latency", "Not measured", "Needs synchronized clocks or an instrumented test"],
    ["ME validation of explanations", "Pending", "Checklist is in the Week 8 guide"],
    ["Advisor approval of coverage definition, 80% reading, time-to-detection target, alarm budgets", "Pending", "Policy decisions"],
    ["Known-mass check on the live rig", "Not performed", "No mass available on the session day"],
    ["30-minute quiet capture", "Not performed", "Required to calibrate live thresholds"],
    ["TLS transport in the demo", "Not performed", "Plain MQTT used"],
    ["Fresh-install and third-party reproduction", "Not performed", "See Section 9.5"],
    ["dt-batch/1.2 specification", "Not available", "Request from CpE-1"],
], [3.0, 1.1, 2.4], "this report")


# ============================================================================================ renderers
def inventory_rows():
    rf = [["No.", "Figure", "Source script or notebook"]] + [[str(n), c.split(". ")[0].rstrip("."), s] for n, c, s in figs]
    rt = [["No.", "Table", "Source"]] + [[str(n), c, s] for n, c, s in tabs]
    return rf, rt


def toc_entries():
    return [(b[1], b[2]) for b in B if b[0] == "h" and b[1] <= 2]


# ---------------------------------------------------------------- Word
NAVY = RGBColor(0x16, 0x34, 0x5c)


def shade(cell, color):
    tcPr = cell._tc.get_or_add_tcPr()
    s = OxmlElement("w:shd")
    s.set(qn("w:val"), "clear")
    s.set(qn("w:color"), "auto")
    s.set(qn("w:fill"), color)
    tcPr.append(s)


def docx_table(doc, rows, widths):
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, row in enumerate(rows):
        for j, val in enumerate(row):
            cell = t.cell(i, j)
            cell.width = Inches(widths[j])
            cell.text = ""
            r = cell.paragraphs[0].add_run(str(val))
            r.font.size = Pt(8.5)
            if i == 0:
                r.bold = True
                shade(cell, "DCE6F2")
    hdr = OxmlElement("w:tblHeader")
    t.rows[0]._tr.get_or_add_trPr().append(hdr)
    doc.add_paragraph().paragraph_format.space_after = Pt(0)


def add_page_number(section):
    p = section.footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run("REPS CpE-2 Final Technical Report  |  Page ").font.size = Pt(8)
    r = p.add_run()
    r.font.size = Pt(8)
    for kind, text in (("begin", None), (None, "PAGE"), ("end", None)):
        if kind:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), kind)
        else:
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = text
        r._r.append(el)


def write_docx(path):
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    sec.left_margin = sec.right_margin = Inches(1.0)
    sec.top_margin = sec.bottom_margin = Inches(0.9)
    add_page_number(sec)
    st = doc.styles["Normal"]
    st.font.name, st.font.size = "Calibri", Pt(10.5)
    st.paragraph_format.space_after = Pt(6)
    for lvl, size in ((1, 16), (2, 12.5), (3, 11)):
        hs = doc.styles[f"Heading {lvl}"]
        hs.font.name, hs.font.size, hs.font.color.rgb = "Calibri", Pt(size), NAVY
    for b in B:
        k = b[0]
        if k == "title":
            p = doc.add_paragraph()
            r = p.add_run(b[1])
            r.bold, r.font.size, r.font.color.rgb = True, Pt(22), NAVY
            for line in b[2]:
                doc.add_paragraph(line).runs[0].font.size = Pt(10)
        elif k == "h":
            h = doc.add_heading(b[2], level=b[1])
            if b[1] == 1 and b[2].startswith("Chapter"):
                h.paragraph_format.space_before = Pt(18)
        elif k == "p":
            doc.add_paragraph(b[1])
        elif k == "note":
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.2)
            r = p.add_run("Note. " + b[1])
            r.italic, r.font.size = True, Pt(9.5)
        elif k in ("ul", "ol"):
            for item in b[1]:
                doc.add_paragraph(item, style="List Bullet" if k == "ul" else "List Number")
        elif k == "code":
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.2)
            r = p.add_run(b[1])
            r.font.name, r.font.size = "Courier New", Pt(8.5)
        elif k == "table":
            cap = doc.add_paragraph()
            r = cap.add_run(f"Table {b[1]}. {b[2]}")
            r.bold, r.font.size = True, Pt(9)
            cap.paragraph_format.keep_with_next = True
            docx_table(doc, b[3], b[4])
        elif k == "fig":
            w = b[4]
            iw, ih = Image.open(b[2]).size
            if w * ih / iw > 7.4:
                w = 7.4 * iw / ih
            doc.add_picture(b[2], width=Inches(min(w, 6.5)))
            doc.paragraphs[-1].paragraph_format.keep_with_next = True
            cap = doc.add_paragraph()
            r = cap.add_run(f"Figure {b[1]}. {b[3]}")
            r.font.size = Pt(9)
        elif k == "toc":
            doc.add_heading("Contents", level=2)
            for lvl, text in toc_entries():
                p = doc.add_paragraph(text)
                p.paragraph_format.space_after = Pt(0)
                p.paragraph_format.left_indent = Inches(0.25 * (lvl - 1))
                p.runs[0].bold = lvl == 1
        elif k == "inventory":
            rf, rt = inventory_rows()
            docx_table(doc, rf, [0.4, 3.9, 2.2])
            docx_table(doc, rt, [0.4, 3.9, 2.2])
        elif k == "break":
            doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    doc.core_properties.title = "CpE-2 Final Technical Report"
    doc.core_properties.author = "Dimitri Cromarty"
    doc.save(path)


# ---------------------------------------------------------------- HTML -> PDF
CSS = """
@page { size: letter; margin: 0.85in 0.9in; @bottom-center { content: "REPS CpE-2 Final Technical Report  |  Page " counter(page); font: 8pt Helvetica; color: #555; } }
body { font-family: Calibri, Carlito, Helvetica, Arial, sans-serif; font-size: 10.5pt; line-height: 1.38; color: #111; margin: 0; }
h1 { font-size: 16pt; color: #16345c; border-bottom: 1.5px solid #4a72a8; padding-bottom: 3px; margin: 20px 0 8px; break-after: avoid; }
h2 { font-size: 12.5pt; color: #16345c; margin: 13px 0 5px; break-after: avoid; }
h3 { font-size: 11pt; color: #24507f; margin: 10px 0 4px; break-after: avoid; }
p { margin: 0 0 7px; } li { margin-bottom: 3px; }
.title { margin: 60px 0 40px; } .title .t { font-size: 22pt; font-weight: bold; color: #16345c; line-height: 1.2; margin-bottom: 16px; }
.note { font-style: italic; font-size: 9.5pt; border-left: 3px solid #d97a2b; padding-left: 8px; }
pre { background: #f2f4f7; padding: 7px 9px; font: 8.3pt Menlo, monospace; white-space: pre-wrap; overflow-wrap: anywhere; break-inside: avoid; }
table { border-collapse: collapse; width: 100%; font-size: 8.6pt; margin: 0 0 11px; } th, td { border: 0.6px solid #8a9bb3; padding: 2.5px 5px; text-align: left; vertical-align: top; }
th { background: #dce6f2; } tr { break-inside: avoid; } thead { display: table-header-group; }
.cap { font-weight: bold; font-size: 9pt; margin: 6px 0 3px; break-after: avoid; }
figure { margin: 6px 0 11px; text-align: center; break-inside: avoid; } figure img { max-width: 100%; max-height: 7.4in; } figcaption { font-size: 9pt; text-align: left; margin-top: 3px; }
.toc { column-count: 2; column-gap: 26px; } .toc div { font-size: 8.8pt; line-height: 1.32; } .toc .l2 { padding-left: 18px; color: #333; } .toc .l1 { font-weight: bold; margin-top: 3px; break-after: avoid; }
.brk { break-after: page; }
"""


def h_table(rows, widths):
    total = sum(widths)
    out = ["<table><colgroup>"] + [f"<col style='width:{100 * w / total:.1f}%'>" for w in widths] + ["</colgroup><thead><tr>"]
    out += [f"<th>{html.escape(str(v))}</th>" for v in rows[0]]
    out.append("</tr></thead><tbody>")
    for row in rows[1:]:
        out.append("<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in row) + "</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def write_html(path):
    o = [f"<!doctype html><html><head><meta charset='utf-8'><title>CpE-2 Final Technical Report</title><style>{CSS}</style></head><body>"]
    e = html.escape
    for b in B:
        k = b[0]
        if k == "title":
            o.append(f"<div class='title'><div class='t'>{e(b[1])}</div>" + "".join(f"<p>{e(x)}</p>" for x in b[2]) + "</div>")
        elif k == "h":
            o.append(f"<h{b[1]}>{e(b[2])}</h{b[1]}>")
        elif k == "p":
            o.append(f"<p>{e(b[1])}</p>")
        elif k == "note":
            o.append(f"<p class='note'>Note. {e(b[1])}</p>")
        elif k in ("ul", "ol"):
            o.append(f"<{k}>" + "".join(f"<li>{e(i)}</li>" for i in b[1]) + f"</{k}>")
        elif k == "code":
            o.append(f"<pre>{e(b[1])}</pre>")
        elif k == "table":
            o.append(f"<div class='cap'>Table {b[1]}. {e(b[2])}</div>" + h_table(b[3], b[4]))
        elif k == "fig":
            rel = os.path.relpath(b[2], OUT)
            o.append(f"<figure><img src='{e(rel)}' style='width:{min(100, 100 * b[4] / 6.4):.0f}%'><figcaption>Figure {b[1]}. {e(b[3])}</figcaption></figure>")
        elif k == "toc":
            o.append("<h2>Contents</h2><div class='toc'>" + "".join(f"<div class='l{lvl}'>{e(t)}</div>" for lvl, t in toc_entries()) + "</div>")
        elif k == "inventory":
            rf, rt = inventory_rows()
            o.append(h_table(rf, [0.4, 3.9, 2.2]) + h_table(rt, [0.4, 3.9, 2.2]))
        elif k == "break":
            o.append("<div class='brk'></div>")
    o.append("</body></html>")
    open(path, "w").write("".join(o))


docx_path = os.path.join(OUT, NAME + ".docx")
html_path = os.path.join(OUT, NAME + ".html")
pdf_path = os.path.join(OUT, NAME + ".pdf")
write_docx(docx_path)
write_html(html_path)
chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
if os.path.exists(chrome):
    subprocess.run([chrome, "--headless=new", "--no-pdf-header-footer", f"--print-to-pdf={pdf_path}", "file://" + html_path],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
print("figures", len(figs), "tables", len(tabs))
for f in (docx_path, pdf_path):
    print(f, os.path.getsize(f) if os.path.exists(f) else "MISSING")
