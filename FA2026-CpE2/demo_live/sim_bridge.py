#!/usr/bin/env python3
"""
sim_bridge.py: stand-in for the bridge rig. Publishes the same packets the CC3220 does (CpE-1's dt-batch/1.1: one signed
message per second with 100 samples at 10 ms, three temperature probes), so the whole demo can be rehearsed without hardware.
Sensor values come from the digital twin for the current physical condition plus noise. It signs with the TEST key
(dt_test_keys.json) unless --keys points at the real keys.json.

    python3 sim_bridge.py                 # 1 batch per second to the broker on this computer
    python3 sim_bridge.py --legacy        # the old schema 1.2.0 packet (AES-ECB + HMAC, one value per packet)

The physical condition (load, position, vibration) follows the dashboard's test-condition selector through the
`demo/rig` topic. The real rig ignores that topic: there you place the weight yourself and then tell the dashboard.
"""
import argparse
import json
import math
import random
import time

import paho.mqtt.client as mqtt

import common
import dtbatch
from twin import Twin

p = argparse.ArgumentParser()
p.add_argument("--broker", default="127.0.0.1")
p.add_argument("--port", type=int, default=1883)
p.add_argument("--interval", type=float, default=1.0, help="seconds per batch (the firmware sends one batch per second = 100 samples)")
p.add_argument("--legacy", action="store_true", help="publish the old schema 1.2.0 packet instead of dt-batch/1.1")
p.add_argument("--keys", help="keys.json to sign with (default: the TEST key)")
p.add_argument("--plain", action="store_true", help="legacy only: publish plain JSON instead of AES hex")
p.add_argument("--day-offset", type=float, nargs=2, default=[18000.0, 45000.0], metavar=("LEFT", "RIGHT"),
               help="how far today's empty-bridge zero sits from the twin's (counts); like the day-to-day shifts seen in the ME data")
p.add_argument("--topic", default=None)
p.add_argument("--device-id", default="CC3220SF_NODE_01")
args = p.parse_args()
args.topic = args.topic or (common.TOPIC_DEVICE if args.legacy else dtbatch.TOPIC_FMT.format(args.device_id))

twin = Twin()
state = {"load_kg": 0.0, "position": "PC", "pwm": 0}


def on_message(cl, ud, msg):
    try:
        state.update(json.loads(msg.payload))
        print("[rig] condition ->", state)
    except ValueError:
        pass


c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="sim-bridge")
c.on_connect = lambda cl, ud, f, rc, pr=None: cl.subscribe(common.TOPIC_RIG)
c.on_message = on_message
c.connect(args.broker, args.port, 30)
c.loop_start()

random.seed()
keys = dtbatch.load_keys(args.keys)
kid, key = dtbatch.key_for(keys, args.device_id)
boot_id = f"{random.getrandbits(32):08x}"
n_samples = max(5, round(args.interval * 100))
seq, t0, t = 0, time.time(), 0.0
print(f"[sim] publishing {'legacy' if args.legacy else 'dt-batch/1.1'} to {args.broker}:{args.port} topic {args.topic} every {args.interval}s")


def batch(seq, t_start):
    """n_samples samples at 10 ms: HX711 values update about every 10th sample (10 Hz), the accelerometer every sample."""
    left0 = twin.strain("left", state["load_kg"], state["position"]) + args.day_offset[0]
    right0 = twin.strain("right", state["load_kg"], state["position"], 24.9) + args.day_offset[1]
    rms = max(0.0005, twin.accel(state["load_kg"], state["position"], state["pwm"]))
    base_t = 24.9 + 0.25 * math.sin(t_start / 40)
    l1, l2, ax, ay, az, cur = [], [], [], [], [], (left0, right0)
    for j in range(n_samples):
        if j % 10 == 0:
            cur = (left0 + random.gauss(0, 5000), right0 + random.gauss(0, 12000))
        l1.append(int(round(cur[0]))); l2.append(int(round(cur[1])))
        ax.append(int(round(random.gauss(0, rms) / dtbatch.ACCEL_LSB)))
        ay.append(int(round((0.02 + random.gauss(0, rms)) / dtbatch.ACCEL_LSB)))
        az.append(int(round((0.91 + random.gauss(0, rms)) / dtbatch.ACCEL_LSB)))
    temps = [round(base_t + 0.55 + random.gauss(0, 0.05), 2), round(base_t + 0.2 + random.gauss(0, 0.05), 2),
             round(base_t + random.gauss(0, 0.05), 2)]       # left end, middle, right end
    return dtbatch.make_batch(args.device_id, kid, boot_id, seq, int(t_start * 1000), l1, l2, ax, ay, az, temps)


while True:
    t = time.time() - t0
    if args.legacy:
        seq += 1
        temp = 24.9 + 0.25 * math.sin(t / 40) + random.gauss(0, 0.05)
        hum = 47.4 + 0.5 * math.sin(t / 55) + random.gauss(0, 0.25)
        left = twin.strain("left", state["load_kg"], state["position"]) + args.day_offset[0] + random.gauss(0, 2000)
        right = twin.strain("right", state["load_kg"], state["position"], 24.9) + args.day_offset[1] + random.gauss(0, 5000)
        accel = max(0.0005, twin.accel(state["load_kg"], state["position"], state["pwm"]) + random.gauss(0, 0.0006))
        pkt = common.make_packet(seq, int(t * 1000), temp, hum, left, right, accel, pwm_duty_us=state["pwm"] * 40)
        c.publish(args.topic, common.encode_wire(pkt, encrypted=not args.plain), qos=1)
    else:
        c.publish(args.topic, dtbatch.dumps_signed(batch(seq, t), key), qos=1)
        seq += 1
    time.sleep(args.interval)
