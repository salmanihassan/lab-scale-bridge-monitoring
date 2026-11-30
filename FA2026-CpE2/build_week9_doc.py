"""Builds outputs/Week9_Survivability_Metric_Definitions.docx from results/Week9_Survivability_*.csv."""
import os

import pandas as pd
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

HERE = os.path.dirname(os.path.abspath(__file__))
res = pd.read_csv(os.path.join(HERE, "results", "Week9_Survivability_Scenarios.csv"))
sweep = pd.read_csv(os.path.join(HERE, "results", "Week9_Survivability_DetectionSweep.csv"))

doc = Document()
sec = doc.sections[0]
sec.page_width, sec.page_height = Inches(8.5), Inches(11)
for side in ("left_margin", "right_margin"):
    setattr(sec, side, Inches(1))
sec.top_margin = sec.bottom_margin = Inches(0.9)
st = doc.styles["Normal"]
st.font.name = "Calibri"; st.font.size = Pt(10.5)
st.element.rPr.rFonts.set(qn("w:eastAsia"), "Calibri")
for name, size in (("Heading 1", 15), ("Heading 2", 12)):
    h = doc.styles[name]; h.font.name = "Calibri"; h.font.size = Pt(size); h.font.bold = True
    h.font.color.rgb = RGBColor(0x1F, 0x4E, 0x79)
    h.element.rPr.rFonts.set(qn("w:eastAsia"), "Calibri")


def shade(cell, hex_fill):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd"); shd.set(qn("w:val"), "clear"); shd.set(qn("w:color"), "auto"); shd.set(qn("w:fill"), hex_fill)
    tcPr.append(shd)


def table(rows, widths, header=True, size=9):
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    t.style = "Table Grid"; t.alignment = WD_TABLE_ALIGNMENT.CENTER; t.autofit = False
    for i, row in enumerate(rows):
        for j, text in enumerate(row):
            c = t.cell(i, j); c.width = Inches(widths[j]); c.text = ""
            p = c.paragraphs[0]; p.paragraph_format.space_after = Pt(1)
            r = p.add_run(str(text)); r.font.size = Pt(size)
            if header and i == 0:
                r.bold = True; shade(c, "DCE6F1")
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def para(text, bold_prefix=None, italic=False, after=4):
    p = doc.add_paragraph(); p.paragraph_format.space_after = Pt(after)
    if bold_prefix:
        p.add_run(bold_prefix).bold = True
    r = p.add_run(text); r.italic = italic
    return p


def bullet(text, bold_prefix=None):
    p = doc.add_paragraph(style="List Bullet"); p.paragraph_format.space_after = Pt(2)
    if bold_prefix:
        p.add_run(bold_prefix).bold = True
    p.add_run(text)


t = doc.add_paragraph(); t.alignment = WD_ALIGN_PARAGRAPH.LEFT
r = t.add_run("Week 9: Survivability Metric Definitions and Measurement Script"); r.bold = True; r.font.size = Pt(19); r.font.color.rgb = RGBColor(0x1F, 0x4E, 0x79)
para("Fall CpE-2 AI anomaly detection  |  Deliverable: metric definitions and measurement scripts  |  Status: definitions proposed, first measurements on the simulated rig", italic=True, after=8)

doc.add_heading("1. What this measures", 1)
para("Survivability asks one question: when part of the bridge monitoring system is attacked or fails, how much of the monitoring keeps working, "
     "and how fast do we notice? The project target is to keep at least 80% monitoring coverage during an attack. This week defines that precisely "
     "enough to be computed from data. Week 10 then runs the attacks and reports the numbers.")

doc.add_heading("2. Channels", 1)
para("Coverage is counted over the five data channels the detector watches. With five channels, losing one leaves exactly 80%, so a single-channel attack "
     "can still meet the target and a two-channel attack cannot.")
table([["Channel", "Sensor", "How the detector checks it"],
       ["S1 load cell L", "HX711 load cell, left support", "Digital twin expected value, tolerance 14,316 counts (14,943 after the daily zero is set)"],
       ["S2 accelerometer", "ADXL345", "Digital twin expected vibration level, tolerance 0.00202 g"],
       ["S3 load cell R", "HX711 load cell, right support", "Digital twin expected value, tolerance 35,238 counts (28,757 after zeroing)"],
       ["S4 temperature", "Temperature sensor", "Baseline learned from the first 15 packets"],
       ["S4 humidity", "Humidity sensor", "Baseline learned from the first 15 packets"]],
      [1.4, 2.0, 3.1])

doc.add_heading("3. Channel states", 1)
para("At every packet each channel is in exactly one state. The state depends on two facts: is the channel really attacked or faulty (truth), and has the detector flagged it.")
table([["State", "Really attacked?", "Flagged?", "Meaning"],
       ["Healthy", "No", "No", "Data is trusted and that trust is correct."],
       ["False alarm", "No", "Yes", "Good data is thrown away for no reason."],
       ["Degraded", "Yes", "Yes", "The system knows the channel is bad and quarantines it. Safe, but the channel is lost."],
       ["Failed", "Yes", "No", "Silent failure. The system still trusts bad data. This is the dangerous one."]],
      [1.1, 1.2, 0.9, 3.3])

doc.add_heading("4. Metrics", 1)
table([["Metric", "Definition", "Target"],
       ["True coverage", "Healthy channels / 5, at each packet. Reported as the minimum and the mean during an attack.", "At least 80% during any single-channel attack"],
       ["Visible coverage", "Channels not flagged / 5. This is what an operator would believe.", "Should equal true coverage"],
       ["Silent-failure gap", "Visible coverage minus true coverage, which equals Failed channels / 5.", "0 once detection has happened"],
       ["Time-to-detection (TTD)", "Packets from the first attacked packet to the first flag on that channel. Seconds = packets x packet interval (assumed 3 s).", "Placeholder: 10 s. Needs an advisor decision."],
       ["Detection rate", "Attacked channels flagged at least once / attacked channels.", "100%"],
       ["Degraded vs failed share", "Share of attacked channel-packets that are Degraded (known) versus Failed (silent).", "Failed share near 0"],
       ["False-alarm share", "False-alarm channel-packets / clean channel-packets, after the baseline is learned.", "Near 0 (Week 7 budget: 1 per day for the whole stack)"]],
      [1.5, 3.4, 1.6])
para("Worked example (the demo spoof: load cell R plus 150,000 counts, re-signed so the signature is still valid). Before the attack all five channels "
     "are Healthy, so coverage is 100%. In the first attacked packet the detector has not yet flagged it, so S3 is Failed for one packet and the "
     "silent-failure gap is 20%. From the next packet S3 is Degraded, true and visible coverage are both 80%, and TTD is 1 packet (3 s at a 3 s interval).")

doc.add_heading("5. How it is measured", 1)
para("The script Week9_Survivability.py runs the real monitor from the live demo (AES, HMAC, freshness, digital twin and baseline checks) on a stream of signed, "
     "encrypted packets. Each scenario injects an attack from packet 40 of 100 and records, per packet, which channels are really attacked and which the monitor flagged. "
     "The metrics above are computed from those two yes/no tables, so the same functions (channel_states, coverage_series, time_to_detection, summarize) "
     "can score real attack captures in Week 10 without change. A packet the monitor rejects (bad signature, replay) counts as flagged on all channels.")
para("Run:  python Week9_Survivability.py   (writes results/Week9_Survivability_Scenarios.csv, Week9_Survivability_DetectionSweep.csv and figures/Week9_Coverage_Timelines.png)", italic=True)

doc.add_heading("6. First measurements (simulated rig, 15 runs per scenario)", 1)
para("These come from a stand-in rig that produces twin-consistent readings with realistic noise. They test the metric definitions and the monitor, "
     "not the real bridge. Week 10 repeats them on real rig data.", italic=True)
rows = [["Scenario", "Detected", "TTD (packets)", "Min true coverage", "Failed share", "Meets 80%"]]
for _, r in res.iterrows():
    if r.kind == "clean":
        rows.append([r.scenario, "-", "-", "100%", "-", "yes (false-alarm share %.1f%%)" % (100 * r.false_alarm_share)])
        continue
    rows.append([r.scenario, "%.0f%%" % (100 * r.detection_rate), "never" if pd.isna(r.ttd_packets) else "%.1f" % r.ttd_packets,
                 "%.0f%%" % (100 * r.min_true_coverage), "%.0f%%" % (100 * r.share_attacked_failed), "yes" if r.meets_coverage_target >= 0.999 else "no"])
table(rows, [2.5, 0.7, 0.8, 0.9, 0.7, 0.9], size=8.5)
fig = os.path.join(HERE, "figures", "Week9_Coverage_Timelines.png")
if os.path.exists(fig):
    doc.add_picture(fig, width=Inches(5.6)); doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    para("Figure: true coverage (solid) and visible coverage (dashed) for four scenarios. The red dotted line is the 80% target.", italic=True)

doc.add_heading("How small an attack is caught (load cell R)", 2)
rows = [["Offset (tolerances)", "Offset (counts)", "Detected", "TTD (packets)", "Failed share"]]
for _, r in sweep.iterrows():
    rows.append(["%.0f" % r.offset_tolerances, "{:,.0f}".format(r.offset_counts), "%.0f%%" % (100 * r.detection_rate),
                 "never" if pd.isna(r.ttd_packets) else "%.1f" % r.ttd_packets, "%.0f%%" % (100 * r.share_attacked_failed)])
table(rows, [1.4, 1.4, 1.0, 1.2, 1.2])

doc.add_heading("7. Weak points already visible (to confirm in Week 10)", 1)
bullet(" The first measurement run found that a sensor which simply stops sending its field was never noticed: detection 0%, that channel Failed for the whole attack, "
       "visible coverage 100%. The monitor now remembers which fields have arrived and flags one that disappears, or arrives as NaN. "
       "The same scenario is now detected in 1 packet. Fixed after the first measurement.", "Silent sensor (fixed).")
bullet(" When the attacker blocks the real packets and replays old authentic ones, the first 30 are rejected as replays, but later ones carry sequence numbers the monitor has not seen yet, "
       "so they are accepted as fresh. The data is 30 packets old and looks normal to the twin, so half of the attacked time is Failed. Checking the board timestamp against the receive time would catch this.", "Delayed replay.")
bullet(" A load cell R offset of 1 tolerance (35,000 counts) is never caught. At 2 tolerances (70,000 counts, roughly 30 to 60 g of equivalent load) it is caught in about 7 packets. At 4 tolerances or more it is caught in 1 packet.", "Small offsets.")
bullet(" Temperature and humidity use the Week 7 tolerances (0.51 degC and 1.51 %RH) so that normal drift over a session does not raise false alarms. "
       "The cost is slower detection of small spoofs: +0.8 degC is caught in about 7 packets and +4 %RH in about 5, and in the three-channel scenario the 0.9 degC temperature spoof is missed in about one run in three.", "Temperature and humidity.")
bullet(" Frozen values need 8 identical packets before they are flagged, so TTD is 8 packets.", "Freeze.")
bullet(" Any attack on two or more channels drops true coverage to 60% or lower, below the 80% target, even though every channel is detected. "
       "This is a limit of the five-channel design, not a detector failure.", "Multi-channel attacks.")

doc.add_heading("8. Assumptions that need confirmation", 1)
bullet(" Equal weight per channel and five channels (temperature and humidity counted separately). Confirm with Dr. Salmani and ME.", "Coverage definition.")
bullet(" Read as: minimum true coverage during an attack stays at or above 80%.", "The 80% target.")
bullet(" The spec gives no number. 10 s is a placeholder. The original plan said under 1 s, which the 3 s packet interval cannot meet.", "TTD target.")
bullet(" 3 s here (firmware). Week 7 assumed 0.26 s. Seconds scale directly with this.", "Packet interval.")
bullet(" The first numbers use simulated data. The real rig needs firmware that sends strain and acceleration (schema 1.2.0) before Week 10 can use real captures.", "Real data.")

for z in doc.settings.element.iter(qn("w:zoom")):
    z.set(qn("w:percent"), "100")      # python-docx template omits the required attribute
out = os.path.join(HERE, "outputs", "Week9_Survivability_Metric_Definitions.docx")
doc.save(out)
print("wrote", out)
