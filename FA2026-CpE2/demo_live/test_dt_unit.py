#!/usr/bin/env python3
"""
test_dt_unit.py: direct tests of the dt-batch/1.1 adapter (dtbatch.py) and of the monitor's handling of it. No broker needed.

    ~/Documents/Research/cpe2_env/bin/python3 test_dt_unit.py

Uses the TEST key (dt_test_keys.json). A fake clock advances one second per batch so freshness and arrival checks are exact.
"""
import json
import random
import sys

import common
import dtbatch
import live_server
from live_server import Monitor
from twin import Twin

results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name} {detail}")


keys = dtbatch.load_keys()
KID, KEY = dtbatch.key_for(keys, "CC3220SF_NODE_01")
RKID, RKEY = dtbatch.key_for(keys, "REPLAY_NODE")
twin = Twin()
random.seed(7)


class Clock:
    t = 1_000_000.0

    @classmethod
    def now(cls):
        return cls.t


live_server.time.time = Clock.now


def batch(seq, boot="1a2b3c4d", t0=None, temps=(25.45, 25.1, 24.9), load=0.0, pos="PC", device="CC3220SF_NODE_01", kid=None,
          l2_none=False, n=100):
    """An honest batch at the twin's level for (load, pos) plus noise, signed with the test key."""
    left = twin.strain("left", load, pos) + random.gauss(0, 800)
    right = twin.strain("right", load, pos, 24.9) + random.gauss(0, 2000)
    l1 = [int(left + random.gauss(0, 3000)) for _ in range(n)]
    l2 = [None if l2_none else int(right + random.gauss(0, 8000)) for _ in range(n)]
    rms = twin.accel(load, pos, 0)
    az = [int((0.91 + random.gauss(0, rms)) / dtbatch.ACCEL_LSB) for _ in range(n)]
    ax = [int(random.gauss(0, rms) / dtbatch.ACCEL_LSB) for _ in range(n)]
    ay = [int(random.gauss(0, rms) / dtbatch.ACCEL_LSB) for _ in range(n)]
    b = dtbatch.make_batch(device, kid or (KID if device == "CC3220SF_NODE_01" else RKID), boot, seq,
                           (t0 if t0 is not None else seq * 1000), l1, l2, ax, ay, az, list(temps))
    return b


def wire(b, key=None, device="CC3220SF_NODE_01"):
    return dtbatch.dumps_signed(b, key or (KEY if device == "CC3220SF_NODE_01" else RKEY))


def feed(mon, b, key=None):
    Clock.t += 1.0
    return mon.process("cc32xx/monitor", wire(b, key, device=b["device_id"]))


print("1. the packet format and the signature")
b = batch(0)
w = wire(b)
check("a signed batch is about 3.6 KB like the firmware's", 3000 < len(w) < 6144, f"({len(w)} B)")
check("verifies with the right key", dtbatch.verify(w, keys)[0] == "ok")
parts = dtbatch.split_signed(w.encode())
check("the signature covers every byte before the closing brace", parts is not None and parts[0] == w.encode()[:w.rindex(',"mac":"')])
flipped = w.replace('"seq":0', '"seq":1', 1)
check("changing one field is caught", dtbatch.verify(flipped, keys)[0] == "bad_mac")
check("changing one sample is caught", dtbatch.verify(w[:900] + ("7" if w[900] != "7" else "8") + w[901:], keys)[0] in ("bad_mac", "malformed"))
check("unsigned payload", dtbatch.verify(w[:w.rindex(',"mac"')] + "}", keys)[0] == "unsigned")
check("unknown key id", dtbatch.verify(wire(dict(b, kid="knope")), keys)[0] == "unknown_kid")
check("a key registered to another device is refused", dtbatch.verify(wire(dict(b, kid=RKID), key=RKEY), keys)[0] == "wrong_key")
check("wrong key bytes", dtbatch.verify(wire(b, key=b"x" * 32), keys)[0] == "bad_mac")
bad = dict(b); del bad["temp_c"]
check("missing field is malformed", dtbatch.verify(dtbatch.dumps_signed(bad, KEY), keys)[0] == "malformed")
short = dict(b, l1=b["l1"][:50])
check("array length must equal n", dtbatch.verify(dtbatch.dumps_signed(short, KEY), keys)[0] == "malformed")

print("2. reduction of a batch to what the twin compares")
r = dtbatch.reduce(json.loads(w))
check("load cells are the median of the samples", abs(r["strain_left"] - twin.strain("left", 0, "PC")) < 10000)
check("accelerometer is the dynamic RMS with gravity removed", abs(r["accel_rms_g"] - twin.accel(0, "PC", 0)) < 0.0015, f"({r['accel_rms_g']})")
check("three temperature probes, right-cell probe used by the twin", r["temps_c"] == [25.45, 25.1, 24.9] and r["temperature_c"] == 24.9)
nb = batch(1, l2_none=True)
check("a load cell with no valid sample is left out", "strain_right" not in dtbatch.reduce(json.loads(wire(nb))))
nb = batch(2, temps=(25.0, None, 24.9))
check("a failed probe is null, not zero", dtbatch.reduce(json.loads(wire(nb)))["temps_c"][1] is None)

print("3. monitor: honest stream, freshness, boots")
mon = Monitor(twin, keys=keys)
evs = [feed(mon, batch(i)) for i in range(25)]
check("honest batches are accepted and normal", all(e["status"] == "normal" for e in evs), str({e["status"] for e in evs}))
check("integrity says HMAC valid", all(e["integrity"] == "HMAC valid" for e in evs))
check("the dashboard gets the three probe temperatures", len(evs[-1]["raw"]["temps_c"]) == 3)
check("no humidity channel (the firmware has none)", "hum" not in evs[-1]["channels"])
e = feed(mon, batch(24))
check("the same batch twice is a duplicate", e["status"] == "rejected" and e["fresh"] == "DUPLICATE")
e = feed(mon, batch(10))
check("an older batch of the same boot is a replay", e["status"] == "rejected" and e["fresh"] == "REPLAY")
e = feed(mon, batch(25))
check("the stream continues after those rejections", e["status"] == "normal" and e["fresh"] == "ACCEPTED", e["fresh"])
e = feed(mon, batch(27))
check("a skipped batch is a gap, still accepted", e["status"] == "normal" and e["fresh"] == "GAP")
e = feed(mon, batch(0, boot="9f9f9f9f", t0=0))
check("a new boot id with seq 0 is a reboot", e["status"] == "normal" and e["fresh"] == "REBOOT_RESET", e["fresh"])
e = feed(mon, batch(28, boot="1a2b3c4d"))
check("the replaced boot is refused for good", e["status"] == "rejected" and e["fresh"] == "STALE_BOOT", e["fresh"])
for i in range(1, 4):
    e = feed(mon, batch(i, boot="9f9f9f9f"))
check("the new boot carries on", e["status"] == "normal")

print("4. junk and forgeries on the monitor topic")
mon = Monitor(twin, keys=keys)
for i in range(20):
    feed(mon, batch(i))
base = dict(mon.baseline)
n0 = mon.counts["rejected"]
Clock.t += 1
junk = [mon.process("t", "ZZZ-not-a-packet"), mon.process("t", '{"schema":"dt-batch/1.1"}'),
        mon.process("t", wire(batch(20), key=b"k" * 32)), mon.process("t", wire(dict(batch(20), kid="knope"))),
        mon.process("t", json.dumps(common.make_packet(5, 123, 25, 47, 1, 1, 0.005)))]
check("every junk packet is rejected", all(j["status"] == "rejected" for j in junk), str([j["integrity"] for j in junk]))
check("junk packets raise an alert naming the layer", all(j["alert"] and j["alert"]["layer"] == "Encryption / tag" for j in junk[:4]))
e = feed(mon, batch(20))
check("junk cannot reset freshness, boots or baselines", e["fresh"] == "ACCEPTED" and mon.baseline == base and mon.last_fmt == "dt", e["fresh"])
check("a validly signed packet in the other format is refused, not switched to", junk[4]["fresh"] == "FORMAT_LOCKED" and junk[4]["integrity"] == "HMAC valid", str(junk[4]["fresh"]))

print("5. three temperature probes")
mon = Monitor(twin, keys=keys)
for i in range(20):
    feed(mon, batch(i))
check("the baseline is learned for the right-cell probe", "temp" in mon.baseline and len(mon.base3) == 3)
al = None
for i in range(20, 26):
    e = feed(mon, batch(i, temps=(25.45 + 3.0, 25.1, 24.9)))       # left probe spoofed +3 C
    al = al or e["alert"]
check("a spoof on one end probe is caught", al is not None and al["channel"] == "temp", str(al and al["category"]))
check("the alert names the probe", al is not None and "probe 1 of 3" in al["channel_name"], str(al and al["channel_name"]))
mon = Monitor(twin, keys=keys)
for i in range(20):
    feed(mon, batch(i))
al = None
for i in range(20, 24):
    e = feed(mon, batch(i, temps=(25.45, None, 24.9)))              # middle probe dies
    al = al or e["alert"]
check("a probe that goes silent is flagged as missing data", al is not None and al["category"] == "Sensor data missing", str(al and al["category"]))
mon = Monitor(twin, keys=keys)
for i in range(20):
    feed(mon, batch(i))
al = None
for i in range(20, 24):
    e = feed(mon, batch(i, l2_none=True))
    al = al or e["alert"]
check("a load cell with no valid samples is flagged as missing data", al is not None and al["channel"] == "strain_right" and al["category"] == "Sensor data missing", str(al and al["category"]))

print("6. data sources")
mon = Monitor(twin, keys=keys)
Clock.t += 1
check("recorded-run packets are ignored while the live board is selected", mon.process("t", wire(batch(0, device="REPLAY_NODE"), RKEY)) is None)
mon.set_source("recorded")
check("live packets are ignored while a recorded run is selected", mon.process("t", wire(batch(0))) is None)
e = feed(mon, batch(0, device="REPLAY_NODE"))
check("recorded packets verify with their own key", e is not None and e["integrity"] == "HMAC valid" and e["source"] == "recorded")

print("7. the load cells really are compared with the twin")
mon = Monitor(twin, keys=keys)
mon.set_condition({"load_kg": 0.5, "position": "PL", "pwm": 0})
evs = [feed(mon, batch(i, load=0.5, pos="PL")) for i in range(20)]
check("0.5 kg at the left end matches the twin", all(e["status"] == "normal" for e in evs), str({e["status"] for e in evs}))
evs = [feed(mon, batch(20 + i, load=1.0, pos="PL")) for i in range(5)]
check("a batch that says 1.0 kg while 0.5 kg is selected is flagged", any(e["status"] == "suspicious" for e in evs))

print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
