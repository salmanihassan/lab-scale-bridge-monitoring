#!/usr/bin/env python3
"""
test_pipeline.py: end-to-end check of the demo pipeline with no browser and no hardware.

Starts a private Mosquitto broker, the live server, the relay and the stand-in rig on spare ports, then listens on the
dashboard's WebSocket and checks the verdicts in every scenario.   python3 test_pipeline.py
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import time

import aiohttp
import paho.mqtt.client as mqtt

import common
import dtbatch

HERE = os.path.dirname(os.path.abspath(__file__))
MQTT_PORT, HTTP_PORT = 18830, 18080
MOSQ = shutil.which("mosquitto") or "/opt/homebrew/opt/mosquitto/sbin/mosquitto"
procs = []


def spawn(args, name):
    p = subprocess.Popen(args, cwd=HERE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    procs.append((name, p))
    return p


seen = {}


async def collect(ws, seconds, want=None):
    """Return the packet events seen in `seconds`."""
    out, end = [], time.time() + seconds
    while time.time() < end:
        try:
            m = await asyncio.wait_for(ws.receive(), timeout=max(0.05, end - time.time()))
        except asyncio.TimeoutError:
            break
        if m.type == aiohttp.WSMsgType.TEXT:
            e = json.loads(m.data)
            if e.get("type") == "packet":
                out.append(e)
            elif "tare" in e:
                seen["tare"] = e["tare"]
    return out


def kinds(evs):
    k = {}
    for e in evs:
        k[e["status"]] = k.get(e["status"], 0) + 1
    return k


async def run():
    results = []

    def check(name, ok, detail=""):
        results.append(ok)
        print(f"  [{'PASS' if ok else 'FAIL'}] {name} {detail}")

    dtbatch.ensure_test_keys()                 # every process below signs/verifies with the same TEST key
    conf = os.path.join(HERE, "logs", "_test_broker.conf")
    os.makedirs(os.path.dirname(conf), exist_ok=True)
    open(conf, "w").write(f"listener {MQTT_PORT} 127.0.0.1\nallow_anonymous true\n")
    spawn([MOSQ, "-c", conf], "broker"); time.sleep(1.0)
    spawn([sys.executable, "live_server.py", "--port", str(MQTT_PORT), "--http-port", str(HTTP_PORT), "--host", "127.0.0.1",
           "--tare-seconds", "3", "--mass-seconds", "3"], "server")
    spawn([sys.executable, "mitm_relay.py", "--port", str(MQTT_PORT)], "relay")
    spawn([sys.executable, "replay_node.py", "--port", str(MQTT_PORT), "--interval", "0.5"], "replay")
    spawn([sys.executable, "sim_bridge.py", "--port", str(MQTT_PORT), "--interval", "0.25"], "rig")
    time.sleep(2.0)

    pub = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="test-pub")
    pub.connect("127.0.0.1", MQTT_PORT, 30); pub.loop_start()

    def control(**kw):
        pub.publish(common.TOPIC_CONTROL, json.dumps(kw), qos=1)

    async with aiohttp.ClientSession() as s, s.ws_connect(f"http://127.0.0.1:{HTTP_PORT}/ws") as ws:
        hello = json.loads((await ws.receive()).data)
        print("connected; twin tolerance:", {k: round(v, 4) for k, v in hello["tolerance"].items()})

        print("1. honest network, nothing placed on the bridge")
        await collect(ws, 6.0)                                   # let the temperature baseline calibrate
        ev = await collect(ws, 4.0)
        check("packets flow", len(ev) >= 8, f"({len(ev)} in 4 s)")
        check("all verified and normal", kinds(ev) == {"normal": len(ev)}, str(kinds(ev)))
        check("signature valid on every packet", all(e["integrity"] == "HMAC valid" for e in ev))
        check("the board's three temperature probes arrive", all(len(e["raw"]["temps_c"]) == 3 for e in ev))
        z = [abs(e["channels"][c]["z"]) for e in ev for c in ("strain_left", "strain_right", "accel", "temp")]
        check("twin agrees with the rig (max |z| under 3)", max(z) < 3, f"(max {max(z):.2f})")

        print("1b. zeroing: today's empty-bridge zero sits 18k / 45k counts from the twin's")
        z0 = [abs(e["channels"][c]["z"]) for e in ev for c in ("strain_left", "strain_right")]
        await ws.send_str(json.dumps({"type": "tare"}))
        await collect(ws, 5.5)
        check("zero measured", seen.get("tare", {}).get("state") == "done", seen.get("tare", {}).get("msg", ""))
        ev = await collect(ws, 3.0)
        z1 = [abs(e["channels"][c]["z"]) for e in ev for c in ("strain_left", "strain_right")]
        check("load-cell z drops after zeroing", sum(z1) / len(z1) < 0.5 * sum(z0) / len(z0), f"(mean |z| {sum(z0)/len(z0):.2f} -> {sum(z1)/len(z1):.2f})")
        check("still all normal", kinds(ev) == {"normal": len(ev)}, str(kinds(ev)))
        await ws.send_str(json.dumps({"type": "condition", "load_kg": 0.5, "position": "PC", "pwm": 0}))
        await collect(ws, 1.0)
        await ws.send_str(json.dumps({"type": "tare"}))
        await collect(ws, 1.5)
        check("zeroing refused while a weight is on", seen.get("tare", {}).get("state") == "refused", seen.get("tare", {}).get("msg", ""))
        await ws.send_str(json.dumps({"type": "condition", "load_kg": 0.0, "position": "PC", "pwm": 0}))
        await collect(ws, 2.0)

        print("2. relay adds +150,000 counts to the right load cell and re-signs it")
        control(mode="offset", channel="strain_right", delta=150000)
        ev = await collect(ws, 4.0)
        sus = [e for e in ev if e["status"] == "suspicious"]
        check("flagged as suspicious", len(sus) >= 8, f"({len(sus)}/{len(ev)})")
        check("signature still valid (crypto alone would accept it)", all(e["integrity"] == "HMAC valid" for e in sus))
        al = [e["alert"] for e in ev if e["alert"]]
        check("alert names the right cell", bool(al) and al[-1]["channel"] == "strain_right", al[-1]["channel"] if al else "")
        check("alert calls it manipulation", bool(al) and al[-1]["category"] == "Possible data manipulation",
              al[-1]["category"] if al else "")

        print("3. relay goes back to honest")
        control(mode="pass")
        ev = await collect(ws, 4.0)
        check("returns to normal", kinds(ev[-8:]) == {"normal": len(ev[-8:])}, str(kinds(ev[-8:])))

        print("4. relay replays old authentic packets")
        control(mode="replay")
        ev = await collect(ws, 3.0)
        rej = [e for e in ev if e["status"] == "rejected"]
        check("replayed packets rejected", len(rej) >= 6, f"({len(rej)}/{len(ev)})")
        check("rejected as replay, signature itself valid", all(e["fresh"] == "REPLAY" and e["integrity"] == "HMAC valid" for e in rej))
        control(mode="pass")
        await collect(ws, 2.5)

        print("5. relay freezes the sensor values")
        control(mode="freeze")
        ev = await collect(ws, 5.0)
        al = [e["alert"] for e in ev if e["alert"]]
        check("frozen value detected", any("Frozen" in a["category"] for a in al), al[-1]["category"] if al else "no alert")
        control(mode="pass")
        await collect(ws, 3.0)

        def layers(evs):
            return {l for e in evs for l in e.get("layers", [])}

        print("5a. a malformed control message must not take the relay down")
        pub.publish(common.TOPIC_CONTROL, "{}", qos=1)
        pub.publish(common.TOPIC_CONTROL, '{"mode":"nonsense"}', qos=1)
        pub.publish(common.TOPIC_CONTROL, "not json", qos=1)
        ev = await collect(ws, 2.5)
        check("relay still forwarding after bad control messages", len(ev) >= 6 and kinds(ev) == {"normal": len(ev)}, str(kinds(ev)))

        print("5b. relay flips a character of every packet in transit")
        control(mode="tamper", prob=1.0)
        ev = await collect(ws, 3.0)
        rej = [e for e in ev if e["status"] == "rejected"]
        check("tampered packets rejected", len(rej) >= 6, f"({len(rej)}/{len(ev)})")
        check("encryption / tag layer named", "Encryption / tag" in layers(rej), str(layers(rej)))
        control(mode="pass")
        ev = await collect(ws, 3.0)
        check("honest again after tampering", kinds(ev[-6:]) == {"normal": len(ev[-6:])}, str(kinds(ev[-6:])))

        print("5c. relay replays old values under a fresh sequence number and timestamp")
        control(mode="freshreplay")
        ev = await collect(ws, 4.0)
        check("fresh-header replay caught by payload history", "Payload history" in layers(ev), str(layers(ev)))
        check("the freshness check alone did not stop it", any(e["fresh"] in ("ACCEPTED", "GAP") and "Payload history" in e["layers"] for e in ev))
        control(mode="pass")
        await collect(ws, 3.0)

        print("5d. relay holds every packet back 1.5 s, then releases a batch")
        control(mode="delay", seconds=1.5)
        ev = await collect(ws, 6.0)
        check("delay caught by arrival timing", "Arrival timing" in layers(ev), str(layers(ev)))
        check("signature and freshness still fine under delay", all(e["integrity"] == "HMAC valid" and e["fresh"] != "REPLAY" for e in ev))
        control(mode="pass")
        ev = await collect(ws, 4.0)
        check("held packets flushed in order, nothing rejected as replay", not [e for e in ev if e["status"] == "rejected"],
              str(kinds(ev)))
        await collect(ws, 3.0)

        print("5e. relay holds a burst of packets for 3 s")
        control(mode="burst", seconds=3)
        ev = await collect(ws, 8.0)
        check("burst delay caught by arrival timing", "Arrival timing" in layers(ev), str(layers(ev)))
        control(mode="pass")
        await collect(ws, 4.0)

        print("5f. a load-cell lead comes loose, then the network starts losing packets")
        control(mode="fault", channel="strain_right")
        ev = await collect(ws, 3.0)
        al = [e["alert"] for e in ev if e["alert"]]
        check("sensor fault called likely", bool(al) and al[-1]["category"] == "Sensor fault likely", al[-1]["category"] if al else "no alert")
        control(mode="pass")
        await collect(ws, 3.0)
        control(mode="drop", prob=0.5)
        ev = await collect(ws, 8.0)
        al = [e["alert"] for e in ev if e["alert"]]
        check("packet loss named, cause undetermined", any(a["category"] == "Packet loss: cause undetermined" for a in al),
              al[-1]["category"] if al else "no alert")
        control(mode="pass")
        await collect(ws, 7.0)

        print("6. operator places 0.5 kg at the centre and tells the dashboard")
        await ws.send_str(json.dumps({"type": "condition", "load_kg": 0.5, "position": "PC", "pwm": 0}))
        await collect(ws, 3.0)
        ev = await collect(ws, 3.0)
        check("twin follows the new condition", kinds(ev) == {"normal": len(ev)}, str(kinds(ev)))
        await ws.send_str(json.dumps({"type": "masscheck"}))
        await collect(ws, 5.0)
        mass = seen.get("tare", {}).get("mass", {})
        check("known-mass check reads the 0.5 kg mass", mass.get("state") == "done", mass.get("msg", ""))
        exp = ev[-1]["channels"]["strain_left"]["twin"]
        check("expected left load cell moved to the 0.5 kg level", 500000 < exp < 600000, f"(expected {exp:,.0f})")

        print("6b. calibration attack: relay scales load cell R by 1.5 while 0.5 kg is on the bridge")
        control(mode="scale", channel="strain_right", factor=1.5)
        ev = await collect(ws, 4.0)
        sus = [e for e in ev if e["status"] == "suspicious"]
        check("scale error flagged by the twin", len(sus) >= 6 and "Digital twin residual" in layers(ev), f"({len(sus)}/{len(ev)}) {layers(ev)}")
        control(mode="pass")
        await collect(ws, 3.0)

        print("6d. Plan B: switch to a recorded ME-2 run, then back to the live board")
        await ws.send_str(json.dumps({"type": "source", "source": "recorded", "run": "T0170"}))
        ev = await collect(ws, 9.0)
        rec = [e for e in ev if e["source"] == "recorded"]
        check("recorded packets arrive under REPLAY_NODE", len(rec) >= 12 and all(e["publisher"] == "REPLAY_NODE" for e in rec), f"({len(rec)} packets)")
        check("no live-board packets leak into the recorded view", all(e["source"] == "recorded" for e in ev))
        check("recorded run says what load it carries", rec and rec[-1]["condition"]["load_kg"] == 0.5 and rec[-1]["condition"]["position"] == "PC")
        ok_rec = [e for e in rec[8:] if e["status"] == "normal"]
        check("the twin agrees with the real ME-2 run (0.5 s windows: acceleration is the noisy channel)", len(ok_rec) >= 0.8 * len(rec[8:]), f"({len(ok_rec)}/{len(rec[8:])} normal)")
        control(mode="offset", channel="strain_right", delta=150000)
        ev = await collect(ws, 4.0)
        check("attack on the recorded stream is caught", sum(e["status"] == "suspicious" for e in ev) >= 5, str(kinds(ev)))
        control(mode="pass")
        await collect(ws, 2.0)
        await ws.send_str(json.dumps({"type": "source", "source": "live"}))
        await collect(ws, 2.0)
        ev = await collect(ws, 3.0)
        check("back on the live board", ev and all(e["source"] == "live" and e["publisher"] != "REPLAY_NODE" for e in ev))
        check("live condition restored", ev[-1]["condition"]["load_kg"] == 0.5, str(ev[-1]["condition"]))

        print("7. forged and corrupt packets injected straight onto the monitor topic")
        kid, key = dtbatch.key_for(dtbatch.load_keys(), "CC3220SF_NODE_01")
        fake = dtbatch.make_batch("CC3220SF_NODE_01", kid, "deadbeef", 0, 1000, [320000] * 25, [600000] * 25, [0] * 25, [0] * 25, [233] * 25, [25.0, 25.0, 25.0])
        good = dtbatch.dumps_signed(fake, key)
        pub.publish(common.TOPIC_MONITOR, good.replace('"l1":[320000', '"l1":[320001', 1), qos=1)          # altered after signing
        pub.publish(common.TOPIC_MONITOR, dtbatch.dumps_signed(dict(fake, kid="kunknown"), key), qos=1)     # key id nobody holds
        pub.publish(common.TOPIC_MONITOR, good[:good.rindex(',"mac"')] + "}", qos=1)                         # no signature
        ev = await collect(ws, 2.0)
        r = [e for e in ev if e["status"] == "rejected"]
        check("dt-batch: altered batch rejected", any(e["integrity"] == "HMAC invalid (bad_mac)" for e in r))
        check("dt-batch: unknown key id rejected", any(e["integrity"] == "Unknown key id" for e in r))
        check("dt-batch: unsigned batch rejected", any(e["integrity"] == "Unsigned or malformed" for e in r))
        check("the live stream was not disturbed by them", all(e["fresh"] in ("ACCEPTED", "GAP") for e in ev if e["status"] != "rejected"))
        bad = common.make_packet(900000, 99999999, 24.9, 47.4, 1, 1, 0.0047)
        bad["telemetry"]["strain_right"] += 5000                      # altered after signing, no key used
        pub.publish(common.TOPIC_MONITOR, common.encode_wire(bad), qos=1)
        pub.publish(common.TOPIC_MONITOR, "ZZZ-not-ciphertext", qos=1)
        ev = await collect(ws, 2.0)
        r = [e for e in ev if e["status"] == "rejected"]
        check("bad signature rejected", any("HMAC invalid" in (e["integrity"] or "") for e in r))
        check("corrupt ciphertext rejected", any((e["integrity"] or "").startswith("AES") for e in r))

    ok = all(results)
    print(f"\n{sum(results)}/{len(results)} checks passed")
    return ok


if __name__ == "__main__":
    try:
        ok = asyncio.run(run())
    finally:
        for name, p in procs:
            p.terminate()
        for name, p in procs:
            try:
                p.wait(timeout=3)
            except Exception:
                p.kill()
            err = p.stderr.read().decode(errors="ignore").strip() if p.stderr else ""
            if err and ("Traceback" in err or "Error" in err):
                print(f"--- {name} stderr:\n{err[-800:]}")
    sys.exit(0 if ok else 1)
