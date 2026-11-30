#!/usr/bin/env python3
"""
replay_node.py: Plan B of the live demo plan. Plays a recorded ME-2 run as signed, encrypted packets at real speed.

    ME-2 raw run (100 Hz) --> [this player] --> cc32xx/telemetry --> relay --> monitor --> dashboard

It publishes under its own device id (REPLAY_NODE), so nothing recorded ever poses as live hardware, and the monitor only
accepts it when the dashboard's data source is set to "recorded". The attack relay sits in front of it exactly as it does
for the live board, so every attack works on the recorded stream too.

It speaks the firmware's dt-batch/1.1: the recordings are already 100 Hz, so each batch is the next 100 raw samples
(both load cells, the three accelerometer axes as counts, the three temperature probes at the end of the batch), signed with the
TEST key unless --keys is given. The recordings have no humidity channel and none is sent. When the run ends the player "reboots":
a new boot_id and sequence number 0, which the monitor treats as a new boot.

Idle until the dashboard asks for a run over demo/replay_ctl. Needs replay_runs.json (build_replay_manifest.py).
"""
import argparse
import json
import os
import time

import numpy as np
import paho.mqtt.client as mqtt
import pandas as pd

import common
import dtbatch

HERE = os.path.dirname(os.path.abspath(__file__))

p = argparse.ArgumentParser()
p.add_argument("--broker", default="127.0.0.1")
p.add_argument("--port", type=int, default=1883)
p.add_argument("--interval", type=float, default=1.0, help="seconds of recording per batch (the firmware sends one batch per second = 100 samples)")
p.add_argument("--keys", help="keys.json to sign with (default: the TEST key)")
p.add_argument("--topic", default=dtbatch.TOPIC_FMT.format(common.REPLAY_ID))
p.add_argument("--manifest", default=os.path.join(HERE, "replay_runs.json"))
args = p.parse_args()

manifest = json.load(open(args.manifest))
runs = {r["id"]: r for r in manifest}
state = {"playing": False, "run": None}
data = {}                         # run id -> arrays, loaded on first use


def load(run_id):
    if run_id not in data:
        d = pd.read_csv(os.path.join(os.path.dirname(HERE), runs[run_id]["path"]))   # relative to the folder above demo_live
        data[run_id] = {k: d[c].to_numpy(float) for k, c in (("t", "time_s"), ("ax", "accel_x_g"), ("ay", "accel_y_g"), ("az", "accel_z_g"),
                                                              ("t1", "temp_left_C"), ("t2", "temp_center_C"), ("t3", "temp_right_C"),
                                                              ("left", "loadcell_left_raw"), ("right", "loadcell_right_raw"))}
    return data[run_id]


def status(cl):
    r = runs.get(state["run"])
    msg = {"playing": state["playing"], "run": state["run"], "label": r["label"] if r else None,
           "condition": r["condition"] if r else None, "runs": [{"id": x["id"], "label": x["label"]} for x in manifest],
           "interval": args.interval}
    cl.publish(common.TOPIC_REPLAY_STATUS, json.dumps(msg), qos=1, retain=True)


keys = dtbatch.load_keys(args.keys)
kid, key = dtbatch.key_for(keys, common.REPLAY_ID)
if key is None:
    raise SystemExit("no signing key for REPLAY_NODE")
boot = {"id": f"{np.random.randint(0, 2**32):08x}"}
N = max(5, round(args.interval * 100))               # samples per batch


def packet(run, k, seq):
    """Batch number k of a run: the next N samples of the 100 Hz recording."""
    d = load(run)
    a, b = k * N, (k + 1) * N
    if b > len(d["t"]):
        return None
    cnt = lambda arr: [None if not np.isfinite(v) else int(round(v / dtbatch.ACCEL_LSB)) for v in arr[a:b]]
    raw = lambda arr: [None if not np.isfinite(v) else int(round(v)) for v in arr[a:b]]
    temps = [round(float(d[x][b - 1]), 2) if np.isfinite(d[x][b - 1]) else None for x in ("t1", "t2", "t3")]
    t0 = int(round(d["t"][a] * 1000))
    return dtbatch.make_batch(common.REPLAY_ID, kid, boot["id"], seq, t0, raw(d["left"]), raw(d["right"]), cnt(d["ax"]), cnt(d["ay"]),
                              cnt(d["az"]), temps)


def on_connect(cl, ud, flags, rc, props=None):
    cl.subscribe(common.TOPIC_REPLAY_CTL, qos=1)
    status(cl)


def on_message(cl, ud, msg):
    try:
        cmd = json.loads(msg.payload.decode())
    except ValueError:
        return
    if cmd.get("cmd") == "play" and cmd.get("run") in runs:
        state.update(playing=True, run=cmd["run"], restart=True)
        print("[replay] playing", runs[cmd["run"]]["label"])
    elif cmd.get("cmd") == "stop":
        state.update(playing=False)
        print("[replay] stopped")
    status(cl)


c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="replay-node")
c.on_connect, c.on_message = on_connect, on_message
c.will_set(common.TOPIC_REPLAY_STATUS, json.dumps({"playing": False, "run": None, "runs": []}), qos=1, retain=True)
c.connect(args.broker, args.port, 30)
c.loop_start()
print(f"[replay] {len(runs)} runs ready; idle until the dashboard picks a source. Packets every {args.interval}s as {common.REPLAY_ID}")

k, seq, nxt = 0, 0, time.time()
while True:
    time.sleep(0.01)
    if not state["playing"]:
        nxt = time.time()
        continue
    if state.pop("restart", False):
        k, seq, nxt = 0, 0, time.time()
    if time.time() < nxt:
        continue
    nxt += args.interval
    pkt = packet(state["run"], k, seq)
    if pkt is None:                      # end of the recording: "reboot" with a new boot id and sequence number 0
        k, seq = 0, 0
        boot["id"] = f"{np.random.randint(0, 2**32):08x}"
        pkt = packet(state["run"], k, seq)
    k += 1
    seq += 1
    c.publish(args.topic, dtbatch.dumps_signed(pkt, key), qos=0)
