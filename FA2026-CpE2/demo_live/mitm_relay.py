#!/usr/bin/env python3
"""
mitm_relay.py: the network between the rig and the monitor, with an attacker on it.

    rig --> [cc32xx/telemetry] --> RELAY --> [cc32xx/monitor] --> live server

In `pass` mode it forwards every packet untouched (an honest network). The dashboard's demo buttons switch it into
an attack mode over the `demo/control` topic. The attacker is assumed to hold the shared keys, which is exactly the
case the project targets: every tampered packet is re-signed, so it passes the cryptographic checks.

Modes (JSON on demo/control):
    {"mode":"pass"}
    {"mode":"offset","channel":"strain_right","delta":150000}   add a constant to one reading, then re-sign
    {"mode":"freeze"}                                           keep sending the last good strain/accel values
    {"mode":"replay"}                                           resend old authentic packets instead of live ones
    {"mode":"drop","prob":0.4}                                  silently drop a share of packets
    {"mode":"tamper","prob":0.5}                                flip one character of some packets in transit (no re-sign)
    {"mode":"scale","channel":"strain_right","factor":1.3}      calibration attack: multiply one reading, then re-sign
    {"mode":"delay","seconds":2}                                hold every packet back by that long (max 20 s)
    {"mode":"burst","seconds":3}                                hold a batch of packets, then release them all at once
    {"mode":"freshreplay"}                                      old sensor values inside a fresh sequence number and timestamp
    {"mode":"fault","channel":"strain_right"}                   stand-in for a physical fault: that reading drops to 0, re-signed
"""
import argparse
import json
import random
import threading
import time
from collections import deque

import paho.mqtt.client as mqtt

import common
import dtbatch

p = argparse.ArgumentParser()
p.add_argument("--broker", default="127.0.0.1")
p.add_argument("--port", type=int, default=1883)
p.add_argument("--keys", help="keys.json the attacker is assumed to hold (default: the TEST key). Needed to re-sign altered dt-batch packets")
args = p.parse_args()
keys = dtbatch.load_keys(args.keys)
dt_history = deque(maxlen=60)           # raw authentic dt-batch payloads, for replay
dt_frozen = {}
CHAN = {"strain_left": "l1", "strain_right": "l2"}     # dashboard channel name -> dt-batch sample array

MODES = {"pass", "offset", "freeze", "replay", "drop", "tamper", "scale", "delay", "burst", "freshreplay", "fault"}
mode = {"mode": "pass"}
history = deque(maxlen=60)       # authentic packets seen, for replay
frozen = {}
replay_i = 0
sent_mode = None
MAX_DELAY_S = 20.0               # stay below the receiver's 30 s stale lockout
held = deque()                   # (release_time, payload) for delay mode
held_lock = threading.Lock()
burst_t0 = None
client = None


def release(everything=False):
    """Publish held packets whose time has come (all of them when the mode changes), oldest first."""
    with held_lock:
        now = time.time()
        while held and (everything or held[0][0] <= now):
            client.publish(common.TOPIC_MONITOR, held.popleft()[1], qos=0)


def releaser():
    while True:
        time.sleep(0.02)
        if held:
            release()


def announce(cl):
    cl.publish(common.TOPIC_RELAY_STATUS, json.dumps(mode), qos=1, retain=True)
    print("[relay] mode ->", mode)


def on_connect(cl, ud, flags, rc, props=None):
    cl.subscribe([(common.TOPIC_DEVICE, 0), (dtbatch.TOPIC_FILTER, 0), (common.TOPIC_CONTROL, 1)])
    announce(cl)


def flip(payload):
    """Corrupt one character of the wire text without touching the signature."""
    i = random.randrange(len(payload))
    c = payload[i]
    pool = "0123456789ABCDEF" if all(ch in "0123456789ABCDEFabcdef" for ch in payload.strip()) else "0123456789"
    new = random.choice([x for x in pool if x != c.upper()])
    return payload[:i] + new + payload[i + 1:]


def tamper(d):
    t = d["telemetry"]
    m = mode["mode"]
    if m == "offset":
        ch = mode.get("channel", "strain_right")
        if ch in t:
            t[ch] = t[ch] + mode.get("delta", 0)
    elif m == "scale":
        ch = mode.get("channel", "strain_right")
        if ch in t:
            t[ch] = int(round(t[ch] * mode.get("factor", 1.3)))
    elif m == "fault":
        ch = mode.get("channel", "strain_right")
        if ch in t:
            t[ch] = 0
    elif m == "freeze":
        for k in ("strain_left", "strain_right", "accel_rms_g"):
            if k in t:
                t[k] = frozen.setdefault(k, t[k])
    return common.sign(d)


def generic(cl, payload, m):
    """Attacks that act on the wire text whatever the packet format (drop, tamper, delay). True if the packet was handled."""
    global burst_t0
    if m == "drop" and random.random() < mode.get("prob", 0.4):
        return True
    if m == "tamper":
        cl.publish(common.TOPIC_MONITOR, flip(payload) if random.random() < mode.get("prob", 0.5) else payload, qos=0)
        return True
    if m in ("delay", "burst"):
        secs = min(max(float(mode.get("seconds", 2)), 0.0), MAX_DELAY_S)
        now = time.time()
        with held_lock:
            if m == "burst":
                if not held:
                    burst_t0 = now
                at = burst_t0 + secs
            else:
                at = now + secs
            held.append((at, payload))
        return True
    return False


def resign(obj):
    """Sign an altered dt-batch packet with the stolen key (the attacker holds it). None if that key is unknown."""
    entry = keys.get(obj.get("kid"))
    return dtbatch.dumps_signed(obj, entry[1]) if entry else None


def mutate_dt(obj):
    m, key = mode["mode"], CHAN.get(mode.get("channel", "strain_right"))
    if m in ("offset", "scale", "fault") and key:
        if m == "offset":
            obj[key] = [None if v is None else int(v + mode.get("delta", 0)) for v in obj[key]]
        elif m == "scale":
            obj[key] = [None if v is None else int(round(v * mode.get("factor", 1.3))) for v in obj[key]]
        else:                                           # a dead load cell reads 0
            obj[key] = [0 if v is not None else None for v in obj[key]]
    elif m == "freeze":                                 # keep sending the first batch's sensor samples
        fz = dt_frozen.setdefault("arrays", {k: list(obj[k]) for k in ("ax", "ay", "az", "l1", "l2")})
        for k, v in fz.items():
            obj[k] = list(v)
    return obj


def handle_dt(cl, payload, m):
    """The firmware's dt-batch/1.1 packet: parse it, alter the samples, re-sign."""
    global replay_i
    try:
        obj = json.loads(payload)
    except ValueError:
        obj = None
    if not isinstance(obj, dict) or obj.get("schema") not in (dtbatch.SCHEMA, "dt-batch/1.2"):
        cl.publish(common.TOPIC_MONITOR, payload, qos=0)
        return
    if m == "replay" and dt_history:
        old = dt_history[replay_i % len(dt_history)]
        replay_i += 1
        cl.publish(common.TOPIC_MONITOR, old, qos=0)             # verbatim: same boot, old seq
        return
    dt_history.append(payload)
    if generic(cl, payload, m):
        return
    if m == "freshreplay":
        pool = list(dt_history)[:-8]                              # authentic batches at least 8 batches old
        if pool:
            old = json.loads(pool[replay_i % len(pool)])
            replay_i += 1
            new = dict(obj)
            for k in ("ax", "ay", "az", "l1", "l2", "l1_new", "l2_new", "temp_c"):
                new[k] = old[k]                                   # old sensor data, current header (boot, seq, t0)
            signed = resign(new)
            if signed:
                cl.publish(common.TOPIC_MONITOR, signed, qos=0)
                return
    if m in ("offset", "scale", "fault", "freeze"):
        signed = resign(mutate_dt(json.loads(payload)))
        if signed:
            cl.publish(common.TOPIC_MONITOR, signed, qos=0)
            return
    cl.publish(common.TOPIC_MONITOR, payload, qos=0)


def on_message(cl, ud, msg):
    global mode, replay_i, burst_t0
    payload = msg.payload.decode("utf-8", "replace")
    if msg.topic == common.TOPIC_CONTROL:
        try:
            new = json.loads(payload)
        except ValueError:
            return
        if not isinstance(new, dict) or new.get("mode") not in MODES:       # ignore anything that is not a known attack mode
            print("[relay] ignored control message:", payload[:80])
            return
        if new.get("mode") != mode.get("mode") or new.get("mode") in ("offset", "scale", "fault"):
            frozen.clear(); dt_frozen.clear(); replay_i = 0
        release(everything=True)               # never leave held packets behind when the attack changes
        mode = new
        announce(cl)
        return
    if dtbatch.is_dt(payload):
        handle_dt(cl, payload, mode["mode"])
        return
    d, why = common.decode_wire(payload)
    encrypted = not payload.lstrip().startswith("{")
    if d is None:                              # not ours to repair: forward as is
        cl.publish(common.TOPIC_MONITOR, payload, qos=0)
        return
    m = mode["mode"]
    if m == "replay" and history:
        old = history[replay_i % len(history)]
        replay_i += 1
        cl.publish(common.TOPIC_MONITOR, common.encode_wire(old, encrypted), qos=0)
        return
    history.append(json.loads(json.dumps(d)))   # keep an authentic copy before any tampering
    if generic(cl, payload, m):
        return
    if m == "freshreplay":
        pool = list(history)[:-8]              # authentic packets at least 8 packets old
        if pool:
            old = pool[replay_i % len(pool)]
            replay_i += 1
            d = json.loads(json.dumps(d))
            d["telemetry"] = json.loads(json.dumps(old["telemetry"]))   # old values, current header
            cl.publish(common.TOPIC_MONITOR, common.encode_wire(common.sign(d), encrypted), qos=0)
            return
    if m in ("offset", "freeze", "scale", "fault"):
        d = tamper(d)
        cl.publish(common.TOPIC_MONITOR, common.encode_wire(d, encrypted), qos=0)
        return
    cl.publish(common.TOPIC_MONITOR, payload, qos=0)


c = client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="mitm-relay")
threading.Thread(target=releaser, daemon=True).start()
c.on_connect, c.on_message = on_connect, on_message
c.will_set(common.TOPIC_RELAY_STATUS, json.dumps({"mode": "offline"}), qos=1, retain=True)
c.connect(args.broker, args.port, 30)
print(f"[relay] {common.TOPIC_DEVICE} and {dtbatch.TOPIC_FILTER} -> {common.TOPIC_MONITOR} via {args.broker}:{args.port}")
c.loop_forever()
