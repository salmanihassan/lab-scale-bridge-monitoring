#!/usr/bin/env python3
"""
build_week4.py  --  rebuilds the CpE-1 Fall 2026 Week 4 static spoofing datasets.

The original generator was lost (it lived in a session scratch folder). This is a
reconstruction, rebuilt on Nov 30 2026 from w04_manifest.json, the episode sidecars,
README.md and the Week 4 Label Definitions document, and checked byte for byte
against the SHA-256 of every delivered file.

  python3 build_week4.py                      rebuild everything into ./rebuild and check
  python3 build_week4.py --only A1-2          rebuild matching files only
  python3 build_week4.py --fix-severity       correct the 503 rows the delivered files band
                                              one level high (output then differs on those rows)

Inputs (read only):
  Week 3 clean carrier  w03_A0-0_none_none_r01.csv   (--carrier, default: the dot-lab work folder)
  ME-2 September 4 cleaned runs                    SP2026-ME2/.../9_4_26/cleaned_data (in this repo)
Outputs: packet/, physical/, cpe2_format/ CSVs under --out. Sidecars and the manifest are not
rewritten: they are the recorded metadata the rebuilt CSVs are checked against.
Needs: Python 3, numpy, pandas, pycryptodome.

How the delivered files were built (all confirmed by matching hashes)
Packet track (temperature_c, humidity; rand() stub carrier):
  - A1.1 and A1.2 use the 428 packets of session S20260501-02. A1.3 uses all 680 packets.
  - Transmitted value = round(f(true), 1), with f an offset, a multiplier, or gain*x + offset (A1.3).
  - HMAC-SHA256 over "device|seq|ts|temp(.1f)|hum(.1f)" and AES-128-ECB (PKCS7) over the compact
    JSON, with the Spring lab keys, so every record verifies at the receiver.
  - deviation_abs is SIGNED (transmitted minus true), rounded to 4 dp. Severity bands |dev|/sigma
    with sigma 0.1 C and 1.5 %RH.
  - episode_elapsed_ms is filled only for rows in the episode's first session (known issue).
Physical track (load_cell_kg):
  - Each run: keep every 10th sample of the file (100 Hz to 10 Hz), drop time < 5000 ms, drop rows
    more than 10 % from the run median on either cell (medians of the decimated, time-cut rows).
  - Run order is filename order. The second T0039 file (L03_PC) is T0039b.
  - Per-position twin fitted on RAW run medians (median left + median right over the whole file),
    zero-load runs shared: total = a_pos + b_pos * load. P00 rows use the PC fit.
  - Pooled fit over all 30 runs, rounded to integers: 936961 counts per kg, intercept 806978
    (= LC_ZERO_OFFSET_COUNTS).
  - A1.1: add kg * 936961 counts to the total, half to each cell. A1.3 zero offset: the same with
    +0.003, -0.007, +0.020 kg, and falsified constant = round(806978 - kg * 936961).
    A1.2: change in total = (T - a_pos) * (k - 1), split by the row's left fraction.
    A1.3 left gain: left cell times 0.98.
  - "true" columns are int-truncated, transmitted columns are rounded from the float values; derived
    columns use the unrounded transmitted values.
  - Expected left fraction = mean over the position's loaded runs of median L / (median L + median R).
  - Temperatures below 10 C or above 50 C are blanked (one row: temp_right_C 0.44 in T0041).
  - Severity = band(|dev| / 0.002) with the documented quirk: stored ratios of 0.980 to 0.995 were
    labeled S1 and 4.975 to 4.990 labeled S3 (503 rows, Label Definitions Section 5 item 4).
CpE-2 flat file: the 680 carrier rows (NORMAL) in carrier order, then every packet episode in
manifest order (SENSOR_OFFSET), with the code, channel, per-row severity, signed deviation and
parameters in notes.
"""
import argparse, csv, hashlib, hmac as H, io, json, os, sys
import numpy as np, pandas as pd
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
ME2 = os.path.join(REPO, "SP2026-ME2", "Fall 2026", "Digital Twin Database", "Twin Data", "9_4_26", "cleaned_data")
DEFAULT_CARRIER = os.path.abspath(os.path.join(REPO, "..", "Fall 2026", "work", "Week 3", "w03_A0-0_none_none_r01.csv"))

AES_KEY = b"LabKey12LabKey12"
HMAC_KEY = bytes([0x4d,0x79,0x53,0x65,0x63,0x75,0x72,0x65,0x44,0x69,0x67,0x69,0x74,0x61,0x6c,0x54,
                  0x77,0x69,0x6e,0x4b,0x65,0x79,0x32,0x30,0x32,0x36,0x21,0x40,0x23,0x24,0x25,0x5e])
PK_HDR = ["packet_id","session_id","fragment_id","host_timestamp","schema_version","device_id","seq_num",
    "timestamp_ms","temperature_c","humidity","pwm_duty_us","pwm_period_us","host_delta_ms","canonical_string",
    "hmac","decrypted","encrypted_hex","receiver_detection_result","episode_id","attack_code","attack_family",
    "attack_active","injection_point","target_layer","target_channel","severity","deviation_abs",
    "ground_truth_value","duration_class","onset_class","episode_elapsed_ms","label_confidence",
    "source_packet_id","source_row_index"]
PH_HDR = ["sample_id","session_id","test_id","source_file","time_ms","applied_load_kg","position_code",
    "lc_left_true","lc_right_true","lc_total_true","lc_left_tx","lc_right_tx","lc_total_tx","left_fraction_tx",
    "load_kg_tx","twin_expected_total","twin_residual_counts","twin_residual_kg","twin_residual_sigma",
    "left_fraction_expected","left_fraction_residual","temp_left_C","temp_center_C","temp_right_C","device_id",
    "seq_num","episode_id","attack_code","attack_family","attack_active","injection_point","target_layer",
    "target_channel","severity","severity_twin_linear","deviation_abs","ground_truth_value","duration_class",
    "onset_class","label_confidence"]
CPE2_HDR = ["packet_id","seq_num","timestamp_ms","attack_type","attack_parameter","encrypted_hex","decrypted",
    "hmac","detection_result","notes"]
PK_SIGMA = {"temperature_c": 0.1, "humidity": 1.5}
A13_PACKET = {"S1": (1.002, 0.05), "S2": (1.008, 0.10), "S3": (1.02, 0.30)}
A13_ZERO_KG = {"S1": 0.003, "S2": -0.007, "S3": 0.020}
LOADS = {"L00": 0.0, "L01": 0.25, "L02": 0.5, "L03": 1.0}
L, R = "loadcell_left_raw", "loadcell_right_raw"


def band(x):
    return "S0" if x < 1 else "S1" if x < 2 else "S2" if x < 5 else "S3"


def to_csv(header, rows):
    b = io.StringIO()
    w = csv.DictWriter(b, fieldnames=header, lineterminator="\r\n")
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return b.getvalue().encode()


# ---------------------------------------------------------------- packet track
def wire(dev, seq, ts, t, h, duty, per):
    c = f"{dev}|{seq}|{ts}|{t:.1f}|{h:.1f}"
    tag = H.new(HMAC_KEY, c.encode(), hashlib.sha256).hexdigest()
    obj = {"schema_version": "1.1.0", "device_id": dev, "seq_num": seq, "timestamp_ms": ts,
           "telemetry": {"temperature_c": t, "humidity": h, "pwm_duty_us": duty, "pwm_period_us": per},
           "hmac": tag}
    pt = json.dumps(obj, separators=(",", ":"))
    ct = AES.new(AES_KEY, AES.MODE_ECB).encrypt(pad(pt.encode(), 16)).hex().upper()
    return c, tag, pt, ct


def packet_episode(e, carrier):
    code, chan, p = e["code"], e["channel"], e["params"]
    if code == "A1.1":
        rows, fn = [r for r in carrier if r["session_id"] == "S20260501-02"], (lambda x: x + p["offset_value"])
    elif code == "A1.2":
        rows, fn = [r for r in carrier if r["session_id"] == "S20260501-02"], (lambda x: x * p["scale_multiplier"])
    else:
        g, o = A13_PACKET[e["target_severity"]]
        assert p["falsified_constant"] == {"gain": g, "offset_c": o}, p
        rows, fn = carrier, (lambda x: g * x + o)
    out, t0, s0 = [], None, rows[0]["session_id"]
    for i, cr in enumerate(rows, 1):
        t, h = float(cr["temperature_c"]), float(cr["humidity"])
        gt = t if chan == "temperature_c" else h
        tx = round(fn(gt), 1)
        if chan == "temperature_c":
            t = tx
        else:
            h = tx
        seq, ts = int(cr["seq_num"]), int(cr["timestamp_ms"])
        c, tag, pt, ct = wire(cr["device_id"], seq, ts, t, h, int(cr["pwm_duty_us"]), int(cr["pwm_period_us"]))
        t0 = ts if t0 is None else t0
        dev = round(tx - gt, 4)
        out.append(dict(packet_id=i, session_id=cr["session_id"], fragment_id=cr["fragment_id"],
            host_timestamp=cr["host_timestamp"], schema_version="1.1.0", device_id=cr["device_id"], seq_num=seq,
            timestamp_ms=ts, temperature_c=t, humidity=h, pwm_duty_us=cr["pwm_duty_us"],
            pwm_period_us=cr["pwm_period_us"], host_delta_ms=cr["host_delta_ms"], canonical_string=c, hmac=tag,
            decrypted=pt, encrypted_hex=ct, receiver_detection_result="ACCEPTED",
            episode_id=f"CPE1-F26-W04-{code}-R01", attack_code=code, attack_family="A1", attack_active=True,
            injection_point="IP-D", target_layer="L1", target_channel=chan,
            severity=band(abs(dev) / PK_SIGMA[chan]), deviation_abs=dev, ground_truth_value=gt,
            duration_class="D3", onset_class="abrupt",
            episode_elapsed_ms=(ts - t0 if cr["session_id"] == s0 else ""), label_confidence="certain",
            source_packet_id=cr["packet_id"], source_row_index=cr["source_row_index"]))
    return to_csv(PK_HDR, out)


def cpe2_flat(man, carrier, packet_csvs):
    b = io.StringIO()
    w = csv.writer(b, lineterminator="\r\n")
    w.writerow(CPE2_HDR)
    pid = 0
    for cr in carrier:
        pid += 1
        w.writerow([pid, cr["seq_num"], cr["timestamp_ms"], "NORMAL", 0, cr["encrypted_hex"], cr["decrypted"],
                    cr["hmac"], "ACCEPTED", f"CpE-1 A0.0 clean; session={cr['session_id']}; episode={cr['episode_id']}"])
    for e in man["episodes"]:
        if e["track"] != "packet":
            continue
        p, code = e["params"], e["code"]
        ap = p["offset_value"] if code == "A1.1" else p["scale_multiplier"] if code == "A1.2" else p["falsified_constant"]["offset_c"]
        pj = json.dumps(p, separators=(",", ":"))
        for r in csv.DictReader(io.StringIO(packet_csvs[e["file"]].decode())):
            pid += 1
            w.writerow([pid, r["seq_num"], r["timestamp_ms"], "SENSOR_OFFSET", ap, r["encrypted_hex"], r["decrypted"],
                        r["hmac"], r["receiver_detection_result"],
                        f"CpE-1 {code} {e['channel']} {r['severity']} dev={float(r['deviation_abs']):+.3f}; "
                        f"params={pj}; episode={r['episode_id']}; injection={r['injection_point']}"])
    return b.getvalue().encode()


# -------------------------------------------------------------- physical track
def temp_ok(v):
    return "" if (v != v or v < 10 or v > 50) else v


def load_physical():
    files = sorted(f for f in os.listdir(ME2) if ("_P00_V00" in f or "_PL_" in f or "_PC_" in f or "_PR_" in f))
    assert len(files) == 30, len(files)
    recs, meds, seen = [], [], set()
    for f in files:
        p = f.split("_")
        tid = p[1] + ("b" if p[1] in seen else "")
        seen.add(p[1])
        d = pd.read_csv(os.path.join(ME2, f))
        meds.append(dict(load=LOADS[p[2]], pos=p[3], ml=d[L].median(), mr=d[R].median()))
        a = d.iloc[::10]
        a = a[a.time_s >= 5000]
        ml, mr = a[L].median(), a[R].median()
        a = a[((a[L] - ml).abs() <= 0.1 * abs(ml)) & ((a[R] - mr).abs() <= 0.1 * abs(mr))]
        for x in a.itertuples(index=False):
            x = x._asdict()
            recs.append(dict(test_id=tid, source_file=f, time_ms=int(x["time_s"]), load=LOADS[p[2]], pos=p[3],
                             lcl=int(x[L]), lcr=int(x[R]), fl=float(x[L]), fr=float(x[R]),
                             tl=temp_ok(x["temp_left_C"]), tc=temp_ok(x["temp_center_C"]), tr=temp_ok(x["temp_right_C"])))
    m = pd.DataFrame(meds)
    m["sm"] = m.ml + m.mr
    fit = {}
    for pos in ("PL", "PC", "PR"):
        s = m[(m.pos == pos) | (m.pos == "P00")]
        b, a = np.polyfit(s.load, s.sm, 1)
        fit[pos] = (a, b)
    fit["P00"] = fit["PC"]
    kp, ap = np.polyfit(m.load, m.sm, 1)
    lfe = {pos: float((m[m.pos == pos].ml / m[m.pos == pos].sm).mean()) for pos in ("PL", "PC", "PR")}
    return recs, fit, int(round(kp)), int(round(ap)), lfe


def physical_episode(idx, e, recs, fit, kp, ap, lfe, fix_severity):
    code, p = e["code"], e["params"]

    def transform(r):
        lf, rf = r["fl"], r["fr"]
        t = lf + rf
        a, _ = fit[r["pos"]]
        if code == "A0.0":
            return lf, rf, t
        if code == "A1.1" or (code == "A1.3" and p["constant_name"] == "LC_ZERO_OFFSET_COUNTS"):
            kg = p["offset_value"] if code == "A1.1" else A13_ZERO_KG[e["target_severity"]]
            if code == "A1.3":
                assert p["original_constant"] == ap and p["falsified_constant"] == int(round(ap - kg * kp)), p
            dt = kg * kp
            return lf + dt / 2, rf + dt / 2, t + dt
        if code == "A1.2":
            dt = (t - a) * (p["scale_multiplier"] - 1)
            return lf + dt * lf / t, rf + dt * rf / t, t + dt
        g = p["falsified_constant"] / p["original_constant"]          # A1.3 LC_LEFT_GAIN
        return lf * g, rf, lf * g + rf

    def severity(dev):
        r = abs(round(dev, 5)) / 0.002
        if not fix_severity and (0.98 <= r < 1 or 4.975 <= r < 5):
            return "S1" if r < 1 else "S3"
        return band(abs(dev) / 0.002)

    out = []
    for i, r in enumerate(recs, 1):
        a, b = fit[r["pos"]]
        tl, tr, tt = transform(r)
        txl, txr, tx = int(round(tl)), int(round(tr)), int(round(tt))
        lf, fe = tl / tt, lfe.get(r["pos"])
        ltrue, ltx = (r["fl"] + r["fr"] - a) / b, (tt - a) / b
        dev, res = ltx - ltrue, tt - a - b * r["load"]
        if code == "A0.0":
            lab = dict(episode_id="CPE1-F26-W04-A0.0-R01-PHY", attack_code="A0.0", attack_family="A0", attack_active=False,
                       injection_point="none", target_layer="none", target_channel="none", severity="none",
                       severity_twin_linear="none", deviation_abs=0.0, ground_truth_value=round(ltrue, 4),
                       duration_class="none", onset_class="none", label_confidence="certain")
        else:
            lab = dict(episode_id=e["episode_id"], attack_code=code, attack_family="A1", attack_active=True,
                       injection_point="IP-D", target_layer="L1", target_channel="load_cell_kg", severity=severity(dev),
                       severity_twin_linear=band(abs(dev) / 0.0144), deviation_abs=round(dev, 5),
                       ground_truth_value=round(ltrue, 4), duration_class="D3", onset_class="abrupt",
                       label_confidence="certain")
        row = dict(sample_id=i, session_id=r["test_id"], test_id=r["test_id"], source_file=r["source_file"],
                   time_ms=r["time_ms"], applied_load_kg=r["load"], position_code=r["pos"], lc_left_true=r["lcl"],
                   lc_right_true=r["lcr"], lc_total_true=r["lcl"] + r["lcr"], lc_left_tx=txl, lc_right_tx=txr,
                   lc_total_tx=tx, left_fraction_tx=round(lf, 4), load_kg_tx=round(ltx, 4),
                   twin_expected_total=int(round(a + b * r["load"])), twin_residual_counts=int(round(res)),
                   twin_residual_kg=round(res / b, 4), twin_residual_sigma=round(res / b / 0.002, 2),
                   left_fraction_expected="" if fe is None else round(fe, 4),
                   left_fraction_residual="" if fe is None else round(lf - fe, 4),
                   temp_left_C=r["tl"], temp_center_C=r["tc"], temp_right_C=r["tr"], device_id="ME2_DAQ_01",
                   seq_num=idx * len(recs) + i)
        row.update(lab)
        out.append(row)
    return to_csv(PH_HDR, out)


# ------------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.path.join(HERE, "rebuild"))
    ap.add_argument("--carrier", default=DEFAULT_CARRIER)
    ap.add_argument("--only", help="rebuild only files whose name contains this text")
    ap.add_argument("--fix-severity", action="store_true", help="correct the 503 known one-band-high rows")
    args = ap.parse_args()

    man = json.load(open(os.path.join(HERE, "w04_manifest.json")))
    carrier = list(csv.DictReader(open(args.carrier)))
    assert len(carrier) == 680, len(carrier)
    want = lambda name: not args.only or args.only in name
    results, packet_csvs = [], {}

    for e in man["episodes"]:
        if e["track"] == "packet":
            data = packet_episode(e, carrier)
            packet_csvs[e["file"]] = data
            if want(e["file"]):
                results.append(("packet", e["file"], data, e["sha256"]))
    if want(man["cpe2_format"]["file"]):
        results.append(("cpe2_format", man["cpe2_format"]["file"], cpe2_flat(man, carrier, packet_csvs),
                        man["cpe2_format"]["sha256"]))
    phys = [e for e in man["episodes"] if e["track"] == "physical"]
    if any(want(e["file"]) for e in phys):
        recs, fit, kp, apc, lfe = load_physical()
        for pos in ("PL", "PC", "PR"):
            mf = man["physical_twin"]["fits"][pos]
            assert round(fit[pos][0], 4) == mf["a"] and round(fit[pos][1], 4) == mf["b"], (pos, fit[pos], mf)
        for idx, e in enumerate(phys):
            if want(e["file"]):
                results.append(("physical", e["file"],
                                physical_episode(idx, e, recs, fit, kp, apc, lfe, args.fix_severity), e["sha256"]))

    bad = 0
    for sub, name, data, sha in results:
        os.makedirs(os.path.join(args.out, sub), exist_ok=True)
        with open(os.path.join(args.out, sub, name), "wb") as f:
            f.write(data)
        got = hashlib.sha256(data).hexdigest()
        ok = got == sha
        bad += not ok
        print(f"{'MATCH' if ok else 'DIFF '}  {sub}/{name}", flush=True)
    print(f"{len(results) - bad} of {len(results)} files match w04_manifest.json")
    sys.exit(1 if bad and not args.fix_severity else 0)


if __name__ == "__main__":
    main()
