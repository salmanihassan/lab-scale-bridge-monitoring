"""
FallCpE1_Loader.py
Fall CpE-2: Anomaly Detection for CC3220SF Vibration Test Rig
Dimitri Cromarty | Howard University CEA | Design for Dependability Lab

Loads Fall CpE-1 attack datasets in the cpe2 format (packet_id, seq_num,
timestamp_ms, attack_type, attack_parameter, encrypted_hex, decrypted, hmac,
detection_result, notes), parses the JSON payload, derives finer labels from the
notes field, and verifies each packet's HMAC independently.

Derived columns:
    temp_c, humidity, pwm_duty_us, pwm_period_us   from the decrypted payload
    session, episode                               from notes
    family     attack family code, e.g. A1.1 (constant offset), A1.2 (gain), A1.3 (calibration constants)
    channel    temperature_c or humidity (attacked sensor)
    severity   S1, S2, S3
    is_attack  attack_type != NORMAL
    base_session, base_packet_id, base_temp, base_hum   the clean packet with the same (seq_num, timestamp_ms)
"""

import hmac as _hmac
import hashlib
import json
import pandas as pd

HMAC_KEY = b"MySecureDigitalTwinKey2026!@#$%^"
DEVICE_ID = "CC3220SF_NODE_01"


def canonical(seq_num, timestamp_ms, temp_c, humidity):
    return f"{DEVICE_ID}|{seq_num}|{timestamp_ms}|{temp_c:.1f}|{humidity:.1f}"


def verify_hmac(df, key=HMAC_KEY):
    """True where the logged HMAC matches HMAC-SHA256 over the canonical string."""
    def ok(r):
        msg = canonical(r.seq_num, r.timestamp_ms, r.temp_c, r.humidity).encode()
        return _hmac.new(key, msg, hashlib.sha256).hexdigest() == r.hmac
    return df.apply(ok, axis=1)


def load_fall_dataset(path):
    df = pd.read_csv(path)
    payload = df["decrypted"].map(json.loads)
    tel = payload.map(lambda d: d["telemetry"])
    df["temp_c"] = tel.map(lambda t: t["temperature_c"])
    df["humidity"] = tel.map(lambda t: t["humidity"])
    df["pwm_duty_us"] = tel.map(lambda t: t["pwm_duty_us"])
    df["pwm_period_us"] = tel.map(lambda t: t["pwm_period_us"])

    n = df["notes"]
    df["session"] = n.str.extract(r"session=([^;]+)")[0]
    df["episode"] = n.str.extract(r"episode=([^;]+)")[0]
    df["family"] = n.str.extract(r"CpE-1 (A\d\.\d)")[0]
    df["channel"] = n.str.extract(r"A\d\.\d (temperature_c|humidity)")[0]
    df["severity"] = n.str.extract(r" (S\d) dev")[0]
    df["is_attack"] = df["attack_type"] != "NORMAL"

    clean = df[~df["is_attack"]].set_index(["seq_num", "timestamp_ms"])[["session", "packet_id", "temp_c", "humidity"]]
    clean.columns = ["base_session", "base_packet_id", "base_temp", "base_hum"]
    df = df.join(clean, on=["seq_num", "timestamp_ms"])
    return df
