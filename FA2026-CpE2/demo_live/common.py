"""
common.py: packet format shared by the stand-in rig, the relay and the live server.

Wire format (same as the CC3220 firmware): MQTT topic `cc32xx/telemetry`, payload = AES-128-ECB hex of a JSON
document (PKCS7 padded), or the plain JSON itself (legacy / test harnesses). The JSON carries an HMAC-SHA256 over
a canonical string. Keys are the project's locked constants (hmac_auth.h, mqtt_client_app.c).

Schemas
    1.0.0 / 1.1.0   temperature_c, humidity (+ pwm fields). Canonical: device|seq|ts|temp|hum
    1.2.0 (PROPOSED for the live rig)  adds strain_left, strain_right (HX711 counts) and accel_rms_g.
                    Canonical: the 1.0.0 string + |strain_left|strain_right|accel_rms (so the new fields are signed).
                    This changes the locked canonical contract, so it needs sign-off from CpE-1 and the advisor.
"""
import hashlib
import hmac
import json
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

HMAC_KEY = bytes([
    0x4d, 0x79, 0x53, 0x65, 0x63, 0x75, 0x72, 0x65, 0x44, 0x69, 0x67, 0x69, 0x74, 0x61, 0x6c, 0x54,
    0x77, 0x69, 0x6e, 0x4b, 0x65, 0x79, 0x32, 0x30, 0x32, 0x36, 0x21, 0x40, 0x23, 0x24, 0x25, 0x5e,
])
AES_KEY = b"LabKey12LabKey12"
DEVICE_ID = "CC3220SF_NODE_01"

TOPIC_DEVICE = "cc32xx/telemetry"      # where the rig publishes
TOPIC_MONITOR = "cc32xx/monitor"       # where the network relay forwards to; the live server listens here
TOPIC_CONTROL = "demo/control"         # commands for the relay (attack modes)
TOPIC_RELAY_STATUS = "demo/relay_status"   # relay reports its current mode
TOPIC_RIG = "demo/rig"                 # physical test condition, for the stand-in rig only
TOPIC_REPLAY_CTL = "demo/replay_ctl"          # {"cmd":"play","run":"T0170"} / {"cmd":"stop"} for the recorded-run player
TOPIC_REPLAY_STATUS = "demo/replay_status"    # the player reports what it is playing (retained)
REPLAY_ID = "REPLAY_NODE"                     # device id of the recorded-run player; never poses as live hardware

SCHEMA_LIVE = "1.2.0"
SUPPORTED = {"1.0.0", "1.1.0", "1.2.0"}


def canonical(d):
    t = d.get("telemetry", {})
    s = f'{d.get("device_id", "UNKNOWN")}|{d.get("seq_num", 0)}|{d.get("timestamp_ms", 0)}|' \
        f'{float(t.get("temperature_c", 0.0)):.1f}|{float(t.get("humidity", 0.0)):.1f}'
    if d.get("schema_version") == "1.2.0":
        s += f'|{int(t.get("strain_left", 0))}|{int(t.get("strain_right", 0))}|{float(t.get("accel_rms_g", 0.0)):.4f}'
    return s


def sign(d):
    d["hmac"] = hmac.new(HMAC_KEY, canonical(d).encode(), hashlib.sha256).hexdigest()
    return d


def verify(d):
    got = d.get("hmac")
    if got is None:
        return False, "missing"
    want = hmac.new(HMAC_KEY, canonical(d).encode(), hashlib.sha256).hexdigest()
    return (True, "ok") if hmac.compare_digest(want, got) else (False, "mismatch")


def encrypt(plain_json: str) -> str:
    return AES.new(AES_KEY, AES.MODE_ECB).encrypt(pad(plain_json.encode(), 16)).hex().upper()


def decrypt(hex_text: str):
    try:
        raw = bytes.fromhex(hex_text.strip())
        return unpad(AES.new(AES_KEY, AES.MODE_ECB).decrypt(raw), 16).decode("utf-8")
    except Exception:
        return None


def encode_wire(d, encrypted=True) -> str:
    j = json.dumps(d, separators=(",", ":"))
    return encrypt(j) if encrypted else j


def decode_wire(payload: str):
    """-> (dict | None, reason). reason is 'ok', 'aes_fail' or 'json_fail'."""
    p = payload.lstrip()
    if not p.startswith("{"):
        p = decrypt(p)
        if p is None:
            return None, "aes_fail"
    try:
        return json.loads(p), "ok"
    except ValueError:
        return None, "json_fail"


def make_packet(seq, ts_ms, temp_c, hum, strain_left, strain_right, accel_rms_g, pwm_duty_us=0, pwm_period_us=10000):
    d = {
        "schema_version": SCHEMA_LIVE, "device_id": DEVICE_ID, "seq_num": int(seq), "timestamp_ms": int(ts_ms),
        "telemetry": {
            "temperature_c": round(float(temp_c), 1), "humidity": round(float(hum), 1),
            "pwm_duty_us": int(pwm_duty_us), "pwm_period_us": int(pwm_period_us),
            "strain_left": int(round(strain_left)), "strain_right": int(round(strain_right)),
            "accel_rms_g": round(float(accel_rms_g), 4),
        },
    }
    return sign(d)
