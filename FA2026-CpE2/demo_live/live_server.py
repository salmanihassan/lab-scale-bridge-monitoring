#!/usr/bin/env python3
"""
live_server.py: the dashboard-room half of the demo.

    rig (CC3220) --WiFi--> MQTT broker --> [this server] --WebSocket--> dashboard in a browser

What it does with every packet from the broker:
  1. decrypt (AES-128-ECB) and parse
  2. verify the HMAC-SHA256 signature          -> reject if invalid
  3. freshness: sequence/timestamp order       -> reject replays, duplicates, stale packets
  4. compare each channel with the digital twin (load cells, vibration) or a calibrated baseline (temperature,
     humidity) and compute z-scores
  5. push the result to every connected dashboard, log it to CSV

Run:  python3 live_server.py            then open http://localhost:8080
"""
import argparse
import asyncio
import csv
import json
import math
import os
import ssl
import time
from collections import deque
from datetime import datetime

import paho.mqtt.client as mqtt
from aiohttp import WSMsgType, web

import common
import dtbatch
from twin import Twin

HERE = os.path.dirname(os.path.abspath(__file__))

Z_SUSPICIOUS = 3.2        # one packet farther than this many tolerances from expected
CONSEC_ALERT = 2          # consecutive suspicious packets before the alert panel fires
WINDOW = 10               # window length for the windowed statistic (Week 7 rule)
WINDOW_ADVISORY = 4.6     # Week 7 advisory threshold for the windowed statistic
CAL_N = 15                # packets used to learn the temperature / humidity baseline
FLOORS = {"temp": 0.5083, "hum": 1.5143}   # minimum baseline spread: Week 7 tolerances (normal drift over a session is larger than sensor noise)
MAX_STALE_S = 30.0
REBOOT_SEQ = 5
FROZEN_N = 8
TARE_S = 30.0             # seconds of empty-bridge data used to measure the day's load-cell zero (live demo plan: 30 s)
TARE_MIN_N = 8            # ... and at least this many packets
MASS_S = 10.0             # seconds of data for the known-mass check
MASS_OK_KG = 0.06         # the twin's mass estimate counts as right within this many kg
TARE_MAX_TOL = 3.0        # refuse a zero more than this many tolerances from the twin's empty-bridge level
ARRIVAL_N = 15            # accepted packets used to learn the normal board-time-to-arrival offset
ARRIVAL_THRESH_S = 0.5    # arrival later than the learned offset by more than this is "delayed" (Week 7 floor was 0.368 s)
HISTORY_N = 200           # recent payloads remembered by the payload-history layer
LOSS_WINDOW = 20          # packets over which sequence-number gaps are counted
LOSS_ALERT = 0.2          # share of missing packets that raises the packet-loss advisory

# detection layers, named as in the live demo plan; every alert and every event says which one fired
L_CRYPTO = "Encryption / tag"
L_FRESH = "Receiver freshness"
L_LOSS = "Receiver freshness (sequence gaps)"
L_ARRIVAL = "Arrival timing"
L_PAYLOAD = "Payload history"
L_TWIN = "Digital twin residual"
L_FREEZE = "Load-freeze detector"
L_FAULT = "Sensor-fault check"
L_BASE = "Baseline check (temp/humidity)"
L_FIELD = "Field check"
FIELD_OF = {"strain_left": "strain_left", "accel": "accel_rms_g", "strain_right": "strain_right", "temp": "temperature_c",
            "hum": "humidity"}

CHANNELS = ["strain_left", "accel", "strain_right", "temp"]   # order used by the dashboard
NAMES = {"strain_left": "Load cell L", "accel": "Accelerometer", "strain_right": "Load cell R", "temp": "Temperature",
         "hum": "Humidity"}
UNITS = {"strain_left": "counts", "strain_right": "counts", "accel": "g", "temp": "°C", "hum": "%RH"}


class Monitor:
    def __init__(self, twin, tare_seconds=TARE_S, mass_seconds=MASS_S, keys=None, temp_right_index=2):
        self.twin = twin
        self.keys = keys if keys is not None else dtbatch.load_keys()   # HMAC keys for dt-batch/1.1 packets (test key until CpE-1 shares theirs)
        self.temp_right_index = temp_right_index        # which of the board's 3 temperature probes is the right-cell one
        self.last_fmt = None                            # "dt" (CC3220SF firmware) or "legacy" (schema 1.2.0); a switch resets the stream
        self.boot_id, self.old_boots = None, set()      # dt-batch boots: a boot that was replaced is never accepted again
        self.cal3, self.base3 = [[], [], []], {}        # per-probe temperature baselines
        self.tare_seconds, self.mass_seconds = tare_seconds, mass_seconds
        self.source = "live"               # "live" board or "recorded" ME-2 run (REPLAY_NODE)
        self.live_saved = None
        self.zeroed = False                # a daily zero has been measured (stays true when a later zero attempt is refused)
        self.seen = set()                  # sensor fields that have appeared, to notice one that goes silent
        self._now = time.time()
        self.tare_t0 = None
        self.mass_state, self.mass_msg, self.mass_buf, self.mass_t0 = "idle", "", [], None
        self.condition = {"load_kg": 0.0, "position": "PC", "pwm": 0}
        self.baseline = {}                 # 'temp' / 'hum' -> (mean, std)
        self.cal = {"temp": [], "hum": []}
        self.counts = {"total": 0, "normal": 0, "suspicious": 0, "rejected": 0}
        self.last_seq = self.last_ts = self.last_wall = None
        self.last_arrival = None           # when the previous validly signed packet arrived (accepted or not)
        self._gap = None
        self.consec = {}
        self.zwin = {}
        self.recent = {}
        self.last_event = None
        self.arr_cal, self.arr_base, self.arr_consec = [], None, 0
        self.ph = deque(maxlen=HISTORY_N)  # payload keys of recent accepted packets
        self.loss = deque(maxlen=LOSS_WINDOW)   # packets missing before each recent packet
        self.rej_since = 0                 # packets that arrived but failed the crypto checks since the last accepted one
        self.offset = {"left": 0.0, "right": 0.0}   # measured zero minus the twin's nominal zero
        self.tare_buf = []
        self.tare_state = "nominal"
        self.tare_msg = "Using the twin's average empty-bridge level. Not yet zeroed for today."

    def tare_info(self):
        return {"state": self.tare_state, "msg": self.tare_msg, "offset": dict(self.offset), "zeroed": self.zeroed,
                "mass": {"state": self.mass_state, "msg": self.mass_msg}}

    def tare(self, relay_mode="unknown"):
        """Start measuring today's load-cell zero from the next tare_seconds of packets (bridge empty, honest network)."""
        if self.source != "live":
            self.tare_state, self.tare_msg = "refused", "Zeroing applies to the live board. Recorded runs already match the twin."
        elif self.condition["load_kg"] > 0:
            self.tare_state, self.tare_msg = "refused", "Zeroing needs an empty bridge: remove the weight and set the load to None first."
        elif relay_mode not in ("pass", "unknown", None):
            self.tare_state, self.tare_msg = "refused", "Zeroing is only allowed on an honest network: an attacker could bake an offset into the zero."
        else:
            self.tare_buf, self.tare_t0 = [], None
            self.tare_state, self.tare_msg = "collecting", f"Measuring the empty-bridge zero: 0 / {self.tare_seconds:.0f} s."
        self.consec.clear(); self.zwin.clear()

    def _tare_collect(self, t):
        if self.tare_state != "collecting" or "strain_left" not in t or "strain_right" not in t:
            return
        if self.condition["load_kg"] > 0:
            self.tare_state, self.tare_msg = "refused", "The load was changed during zeroing."
            return
        if self.tare_t0 is None:
            self.tare_t0 = self._now
        self.tare_buf.append((float(t["strain_left"]), float(t["strain_right"]), float(t.get("temperature_c", self.twin.temp_ref))))
        el = self._now - self.tare_t0
        if el < self.tare_seconds or len(self.tare_buf) < TARE_MIN_N:
            self.tare_msg = f"Measuring the empty-bridge zero: {el:.0f} / {self.tare_seconds:.0f} s ({len(self.tare_buf)} packets)."
            return
        med = lambda i: sorted(r[i] for r in self.tare_buf)[len(self.tare_buf) // 2]
        temp0 = med(2)
        off = {"left": med(0) - self.twin.strain("left", 0, "PC"),
               "right": med(1) - self.twin.strain("right", 0, "PC", temp0)}
        worst = max(abs(off["left"]) / self.twin.tolerance["left"], abs(off["right"]) / self.twin.tolerance["right"])
        if worst > TARE_MAX_TOL:
            self.tare_state = "refused"
            self.tare_msg = (f"The empty-bridge reading is {worst:.1f} tolerances from what the twin expects. "
                             "Check the rig (weight still on? sensor fault?) before zeroing.")
            return
        self.offset = off
        self.tare_state = "done"
        self.zeroed = True
        self.tare_msg = (f"Zeroed from {len(self.tare_buf)} packets. Offset vs twin: left {off['left']:+,.0f}, right {off['right']:+,.0f} counts. "
                         "Tolerance now excludes the day-to-day zero shift. Next: place the 0.5 kg mass and run the known-mass check.")

    def masscheck(self, relay_mode="unknown"):
        """With a known mass on the bridge and the matching load and position selected, ask the twin what it thinks the mass is."""
        c = self.condition
        if self.source != "live":
            self.mass_state, self.mass_msg = "refused", "The known-mass check is for the live board."
        elif c["load_kg"] <= 0:
            self.mass_state, self.mass_msg = "refused", "Place the mass on the bridge, then set the load and position in Test condition first."
        elif relay_mode not in ("pass", "unknown", None):
            self.mass_state, self.mass_msg = "refused", "The check only runs on an honest network."
        else:
            self.mass_buf, self.mass_t0 = [], None
            self.mass_state, self.mass_msg = "collecting", f"Reading the mass: 0 / {self.mass_seconds:.0f} s."

    def _mass_collect(self, t):
        if self.mass_state != "collecting" or "strain_left" not in t or "strain_right" not in t:
            return
        if self.mass_t0 is None:
            self.mass_t0 = self._now
        self.mass_buf.append((float(t["strain_left"]), float(t["strain_right"]), float(t.get("temperature_c", self.twin.temp_ref))))
        el = self._now - self.mass_t0
        if el < self.mass_seconds or len(self.mass_buf) < TARE_MIN_N:
            self.mass_msg = f"Reading the mass: {el:.0f} / {self.mass_seconds:.0f} s."
            return
        med = lambda i: sorted(r[i] for r in self.mass_buf)[len(self.mass_buf) // 2]
        c = self.condition
        est = [self.twin.kg_from_strain("left", c["position"], med(0) - self.offset["left"]),
               self.twin.kg_from_strain("right", c["position"], med(1) - self.offset["right"], med(2))]
        est = [e for e in est if e is not None]
        if not est:
            self.mass_state, self.mass_msg = "refused", "At this position neither load cell moves enough to read a mass. Use left, center or right."
            return
        kg = sum(est) / len(est)
        err = kg - c["load_kg"]
        ok = abs(err) <= MASS_OK_KG
        self.mass_state = "done" if ok else "off"
        zeroed = "" if self.zeroed else " The bridge was not zeroed today, so this includes the day-to-day zero shift."
        self.mass_msg = (f"Twin reads {kg:.3f} kg for the {c['load_kg']:g} kg mass (error {err:+.3f} kg). " +
                         ("The twin agrees with the mass, so the reference is good for this session." if ok else
                          "Too far off. Check the zero, the mass position and the load selected.") + zeroed)

    def set_source(self, src):
        """Switch between the live board and a recorded run. Each has its own freshness, baseline and zero, so reset them."""
        if src == self.source:
            return
        if self.source == "live":
            self.live_saved = (dict(self.offset), self.tare_state, self.tare_msg, dict(self.condition), self.zeroed)
        self.source = src
        self.reset_stream()
        if src == "recorded":
            self.offset = {"left": 0.0, "right": 0.0}
            self.zeroed = False
            self.tare_state, self.tare_msg = "nominal", "Recorded runs match the twin's own levels, so no re-zero is needed."
        elif self.live_saved:
            self.offset, self.tare_state, self.tare_msg, cond, self.zeroed = self.live_saved
            self.condition = dict(cond)
        self.mass_state, self.mass_msg = "idle", ""

    def reset_stream(self):
        self.last_seq = self.last_ts = self.last_wall = self.last_arrival = self._gap = None
        self.consec.clear(); self.zwin.clear(); self.recent.clear(); self.ph.clear(); self.loss.clear()
        self.arr_cal, self.arr_base, self.arr_consec = [], None, 0
        self.rej_since = 0
        self.seen.clear()
        self.boot_id, self.old_boots = None, set()
        self.last_fmt = None
        self.baseline.clear(); self.cal = {"temp": [], "hum": []}; self.cal3, self.base3 = [[], [], []], {}

    # ------------------------------------------------------------------ controls
    def set_condition(self, c):
        self.condition = {"load_kg": float(c.get("load_kg", 0)), "position": c.get("position", "PC"),
                          "pwm": int(c.get("pwm", 0))}
        self.consec.clear(); self.zwin.clear(); self.recent.clear()
        self.mass_state, self.mass_msg = "idle", ""

    def calibrate(self):
        self.baseline.clear(); self.cal = {"temp": [], "hum": []}; self.cal3, self.base3 = [[], [], []], {}
        self.consec.clear(); self.zwin.clear()

    # ------------------------------------------------------------------ freshness
    def _fresh(self, seq, ts, now):
        if self.last_seq is None:
            return True, "ACCEPTED"
        if seq <= self.last_seq:
            if seq == self.last_seq:
                return False, "DUPLICATE"
            if seq <= REBOOT_SEQ and self.last_seq > REBOOT_SEQ:
                return True, "REBOOT_RESET"
            return False, "REPLAY"
        if self.last_ts is not None and ts <= self.last_ts:
            return False, "REPLAY"
        if self._gap is not None and self._gap > MAX_STALE_S:
            return False, "STALE"
        if seq > self.last_seq + 1:
            return True, "GAP"
        return True, "ACCEPTED"

    # ------------------------------------------------------------------ main entry
    def process(self, topic, payload):
        now = time.time()
        self._now = now
        if dtbatch.is_dt(payload):
            return self._process_dt(topic, payload, now)
        pre, _ = common.decode_wire(payload)
        if pre is not None and (pre.get("device_id") == common.REPLAY_ID) != (self.source == "recorded"):
            return None                    # the other data source: ignored, not counted
        ev = self._new_event(topic, now)
        d, why = common.decode_wire(payload)
        if d is None:
            ev["integrity"] = "AES decrypt failed" if why == "aes_fail" else "Malformed payload"
            ev["reason"] = ev["integrity"]
            self.rej_since += 1
            return self._finish(ev, "rejected", alert=self._reject_alert(ev, "Rejected: payload could not be decrypted",
                                "The ciphertext is corrupt or was encrypted with a different key.", L_CRYPTO))
        ev["publisher"] = d.get("device_id", "unknown"); ev["seq"] = d.get("seq_num"); ev["board_ms"] = d.get("timestamp_ms")
        ver = d.get("schema_version", "legacy")
        if ver not in common.SUPPORTED:
            ev["integrity"] = f"Unknown schema {ver}"; ev["reason"] = ev["integrity"]
            return self._finish(ev, "rejected")
        ok, why = common.verify(d)
        ev["integrity"] = "HMAC valid" if ok else f"HMAC invalid ({why})"
        if not ok:
            ev["reason"] = "HMAC signature does not match"
            self.rej_since += 1
            return self._finish(ev, "rejected", alert=self._reject_alert(ev, "Rejected: signature check failed",
                                "The HMAC does not match the message. The packet was altered or forged without the key.",
                                L_CRYPTO))
        if not self._lock_format("legacy"):
            return self._reject_fresh(ev, "FORMAT_LOCKED")
        self._gap = None if self.last_arrival is None else now - self.last_arrival
        self.last_arrival = now
        accepted, fresh = self._fresh(int(d.get("seq_num", 0)), int(d.get("timestamp_ms", 0)), now)
        ev["fresh"] = fresh
        if not accepted:
            return self._reject_fresh(ev, fresh)
        return self._accepted(ev, d.get("telemetry", {}), now, int(d["seq_num"]), int(d["timestamp_ms"]),
                              int(d.get("timestamp_ms", 0)), fresh)

    def _lock_format(self, fmt):
        """The first authentic packet fixes the stream's format. A packet in the other format is refused, never switched to:
        the legacy HMAC key is public (it is in the repo), so accepting it mid-stream would let anyone reset freshness, boots and
        baselines. A new format needs a deliberate reset (switching the data source or restarting the server)."""
        if self.last_fmt not in (None, fmt):
            return False
        self.last_fmt = fmt
        return True

    def _new_event(self, topic, now):
        self.counts["total"] += 1
        return {"type": "packet", "source": self.source, "wall": now, "topic": topic, "publisher": "unknown", "seq": None, "board_ms": None,
                "integrity": None, "fresh": None, "status": "rejected", "reason": "", "channels": {},
                "alert": None, "condition": self.condition, "counts": None, "layers": [], "relay": None}

    def _reject_fresh(self, ev, fresh):
        ev["fresh"] = ev["reason"] = fresh
        return self._finish(ev, "rejected", alert=self._reject_alert(ev, f"Rejected: {fresh.lower().replace('_', ' ')} packet",
                            ("The signature is valid, but this stream already runs in the other packet format. A different format is refused so it "
                             "cannot reset the stream's state (FORMAT_LOCKED)." if fresh == "FORMAT_LOCKED" else
                             f"The signature is valid, but the sequence number, boot or timestamp is not newer than what was "
                             f"accepted before ({fresh}). Old authentic data is being resent."), L_FRESH))

    _DT_WHY = {"unsigned": ("Unsigned or malformed", "The payload does not end in a valid signature, so nothing in it can be trusted."),
               "malformed": ("Malformed payload", "The payload is not a valid dt-batch/1.1 message."),
               "unknown_kid": ("Unknown key id", "The packet names a signing key this receiver does not hold."),
               "wrong_key": ("Key does not belong to this device", "The signing key is registered to a different device id."),
               "bad_mac": ("HMAC invalid (mismatch)", "The HMAC does not match the message. The packet was altered or forged without the key.")}

    def _process_dt(self, topic, payload, now):
        """One second of CC3220SF data (dt-batch/1.1): format, key, HMAC over the exact bytes, boot/seq freshness, then the twin."""
        try:
            peek = json.loads(payload)
        except ValueError:
            peek = None
        dev = peek.get("device_id") if isinstance(peek, dict) else None
        if dev is not None and (dev == common.REPLAY_ID) != (self.source == "recorded"):
            return None                    # the other data source: ignored, not counted
        ev = self._new_event(topic, now)
        verdict, d = dtbatch.verify(payload, self.keys)
        if isinstance(d, dict) and "device_id" in d:
            ev["publisher"], ev["seq"], ev["board_ms"] = d["device_id"], d.get("seq"), d.get("t0_ms")
        if verdict != "ok":
            label, text = self._DT_WHY[verdict]
            ev["integrity"] = label if verdict != "bad_mac" else "HMAC invalid (bad_mac)"
            ev["reason"] = ev["integrity"]
            self.rej_since += 1
            return self._finish(ev, "rejected", alert=self._reject_alert(ev, "Rejected: signature check failed", text, L_CRYPTO))
        ev["integrity"] = "HMAC valid"
        if not self._lock_format("dt"):
            return self._reject_fresh(ev, "FORMAT_LOCKED")
        self._gap = None if self.last_arrival is None else now - self.last_arrival
        self.last_arrival = now
        accepted, fresh = self._fresh_dt(d["boot_id"], d["seq"], d["t0_ms"])
        ev["fresh"] = fresh
        if not accepted:
            return self._reject_fresh(ev, fresh)
        if fresh == "REBOOT_RESET" and self.boot_id is not None:
            self.old_boots.add(self.boot_id)
        self.boot_id = d["boot_id"]
        return self._accepted(ev, dtbatch.reduce(d, self.temp_right_index), now, d["seq"], d["t0_ms"], dtbatch.board_end_ms(d), fresh)

    def _fresh_dt(self, boot_id, seq, ts):
        """boot_id + seq must move forward; a boot that was replaced earlier is refused (CpE-1 receiver rules)."""
        if self.last_seq is None:
            return True, "ACCEPTED"
        if boot_id != self.boot_id:
            return (False, "STALE_BOOT") if boot_id in self.old_boots else (True, "REBOOT_RESET")
        if seq == self.last_seq:
            return False, "DUPLICATE"
        if seq < self.last_seq or (self.last_ts is not None and ts <= self.last_ts):
            return False, "REPLAY"
        if self._gap is not None and self._gap > MAX_STALE_S:
            return False, "STALE"
        return (True, "GAP") if seq > self.last_seq + 1 else (True, "ACCEPTED")

    def _accepted(self, ev, tel, now, seq, ts, board_ms, fresh):
        """Everything after a packet has passed integrity and freshness: loss counting, twin/baseline checks, alerts."""
        missed = 0 if self.last_seq is None else max(0, seq - self.last_seq - 1 - self.rej_since)
        self.rej_since = 0
        if fresh == "REBOOT_RESET":
            self.arr_cal, self.arr_base, self.arr_consec = [], None, 0
            self.loss.clear(); self.ph.clear()
            missed = 0
        self.last_seq, self.last_ts, self.last_wall = seq, ts, now
        self.loss.append(missed)

        t, bad = self._sanitize(tel)
        ev["channels"] = self._channels(t, bad)
        ev["raw"] = t
        sus = [c for c, v in ev["channels"].items() if v["status"] == "suspicious"]
        ev["status"] = "suspicious" if sus else "normal"
        alert = self._alert(ev, sus)
        if alert:
            ev["layers"].append(alert["layer"])
        extra = [a for a in (self._payload_alert(ev, t), self._arrival_alert(ev, now, board_ms), self._loss_alert(ev)) if a]
        for a in extra:
            ev["layers"].append(a["layer"])
            if ev["status"] == "normal" and a["severity"] == "critical":
                ev["status"] = "suspicious"
        return self._finish(ev, ev["status"], alert=alert or (extra[0] if extra else None))

    # ------------------------------------------------------------------ channels
    @staticmethod
    def _sanitize(t):
        """Drop readings that are not finite numbers (NaN, inf, text). They are reported as a missing sensor, never as 'normal'."""
        bad, clean = set(), dict(t)
        for name, field in FIELD_OF.items():
            if field in clean:
                try:
                    ok = math.isfinite(float(clean[field]))
                except (TypeError, ValueError):
                    ok = False
                if not ok:
                    del clean[field]
                    bad.add(name)
        return clean, bad

    def _channels(self, t, bad=()):
        c = self.condition
        out = {}
        self._tare_collect(t)
        self._mass_collect(t)
        tol = self.twin.tol_tared if self.zeroed else self.twin.tolerance
        temp_live = t.get("temperature_c")
        temp_for_corr = self.baseline["temp"][0] if "temp" in self.baseline else temp_live   # spoof-resistant
        specs = []
        if "strain_left" in t:
            specs.append(("strain_left", float(t["strain_left"]), self.twin.strain("left", c["load_kg"], c["position"]) + self.offset["left"],
                          tol["left"]))
        if "accel_rms_g" in t:
            specs.append(("accel", float(t["accel_rms_g"]), self.twin.accel(c["load_kg"], c["position"], c["pwm"]),
                          tol["accel"]))
        if "strain_right" in t:
            specs.append(("strain_right", float(t["strain_right"]),
                          self.twin.strain("right", c["load_kg"], c["position"], temp_for_corr) + self.offset["right"],
                          tol["right"]))
        for name, obs, exp, tol in specs:
            out[name] = self._score(name, obs, exp, tol)
        for name, field in FIELD_OF.items():
            if field in t:
                self.seen.add(name)
            elif name in self.seen or name in bad:   # a field that used to arrive has gone silent, or arrived as NaN
                out[name] = {"obs": None, "twin": None, "tol": None, "z": None, "wz": None, "status": "suspicious",
                             "missing": True, "frozen": False, "fault": False}
        probes = t.get("temps_c") if isinstance(t.get("temps_c"), list) and len(t["temps_c"]) == 3 else None
        if probes is not None:
            out.pop("temp", None)
            self._temp3(out, probes)
        for name, key, field in (("temp", "temp", "temperature_c"), ("hum", "hum", "humidity")):
            if field not in t or (name == "temp" and probes is not None):
                continue
            obs = float(t[field])
            if key not in self.baseline:
                self.cal[key].append(obs)
                out[name] = {"obs": obs, "twin": None, "tol": None, "z": None, "wz": None, "status": "calibrating",
                             "note": f"learning baseline {len(self.cal[key])}/{CAL_N}"}
                if len(self.cal[key]) >= CAL_N:
                    xs = self.cal[key]; m = sum(xs) / len(xs)
                    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))
                    self.baseline[key] = (m, max(sd, FLOORS[key]))
            else:
                m, sd = self.baseline[key]
                out[name] = self._score(name, obs, m, sd)
        return out

    def _temp3(self, out, probes):
        """Three DS18B20 probes, each against its own learned baseline. The 'temp' channel shows the right-cell probe (the one the
        twin uses) unless another probe is suspicious, in which case it shows the worst one."""
        ri = self.temp_right_index
        if "temp" not in self.baseline:
            for i, v in enumerate(probes):
                if v is not None:
                    self.cal3[i].append(float(v))
            shown = probes[ri] if probes[ri] is not None else next((v for v in probes if v is not None), None)
            if shown is None:
                return
            n = len(self.cal3[ri])
            out["temp"] = {"obs": float(shown), "twin": None, "tol": None, "z": None, "wz": None, "status": "calibrating",
                           "note": f"learning baseline {n}/{CAL_N}"}
            if n >= CAL_N:
                for i in range(3):
                    xs = self.cal3[i]
                    if len(xs) >= 3:
                        m = sum(xs) / len(xs)
                        sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))
                        self.base3[i] = (m, max(sd, FLOORS["temp"]))
                if self.base3:
                    self.baseline["temp"] = self.base3.get(ri) or next(iter(self.base3.values()))
            return
        scored = {}
        for i, v in enumerate(probes):
            if i not in self.base3:
                continue
            if v is None:                                  # a probe that was reading has gone silent
                scored[i] = {"obs": None, "twin": None, "tol": None, "z": None, "wz": None, "status": "suspicious",
                             "missing": True, "frozen": False, "fault": False}
                continue
            m, sd = self.base3[i]
            scored[i] = self._score(f"temp#{i}", float(v), m, sd)
        if not scored:
            return
        bad = [i for i, sc in scored.items() if sc["status"] == "suspicious"]
        pick = max(bad, key=lambda i: abs(scored[i]["z"] or 0)) if bad else (ri if ri in scored else next(iter(scored)))
        out["temp"] = dict(scored[pick], probe=pick)

    def _score(self, name, obs, exp, tol):
        z = (obs - exp) / tol if tol else 0.0
        w = self.zwin.setdefault(name, deque(maxlen=WINDOW)); w.append(z)
        wz = (sum(w) / len(w)) * math.sqrt(len(w)) if len(w) == WINDOW else None
        r = self.recent.setdefault(name, deque(maxlen=FROZEN_N)); r.append(obs)
        frozen = not name.startswith("temp") and name != "hum" and len(r) == FROZEN_N and len(set(r)) == 1
        fault = obs <= 0 or (name == "accel" and obs < 0.0003)
        status = "suspicious" if (abs(z) > Z_SUSPICIOUS or frozen or fault) else "normal"
        return {"obs": obs, "twin": exp, "tol": tol, "z": z, "wz": wz, "status": status,
                "frozen": frozen, "fault": fault}

    # ------------------------------------------------------------------ alerts
    def _alert(self, ev, sus):
        for name in ev["channels"]:
            self.consec[name] = self.consec.get(name, 0) + 1 if name in sus else 0
        firing = [c for c in sus if self.consec.get(c, 0) >= CONSEC_ALERT]
        adv = [c for c, v in ev["channels"].items() if v.get("wz") is not None and abs(v["wz"]) > WINDOW_ADVISORY]
        if not firing and not adv:
            return None
        ch = firing or adv
        v = ev["channels"][ch[0]]
        frozen = [c for c in ch if ev["channels"][c].get("frozen")]
        faulty = [c for c in ch if ev["channels"][c].get("fault")]
        missing = [c for c in ch if ev["channels"][c].get("missing")]
        if missing:
            cat, sev = "Sensor data missing", "warning"
            why = ("The packet is authentic, but it no longer carries a value for this sensor although earlier packets did. "
                   "A dead sensor, a loose lead or a stripped field would all look like this.")
        elif faulty:
            cat, sev = "Sensor fault likely", "warning"
            why = "The reading is zero or implausibly small, which looks like a dropout. Inspect the sensor before assuming an attack."
        elif frozen:
            cat, sev = "Frozen value: possible replayed or stuck sensor", "critical"
            why = "The same value repeated with no noise, which a live sensor cannot do. The signature is valid, but the data is not live."
        elif len(ch) >= 2 and {"strain_left", "strain_right"} <= set(ch):
            cat, sev = "Physical event or wrong test condition", "warning"
            why = "Both load cells moved together. A real load change does this. If you did not change the load, check the test-condition selector."
        else:
            cat, sev = "Possible data manipulation", "critical"
            why = ("The message is cryptographically authentic (HMAC valid) but physically implausible for the current test "
                   "condition. Crypto checks alone would have accepted it.")
        layer = (L_FIELD if missing else L_FAULT if faulty else L_FREEZE if frozen else L_BASE if ch[0] in ("temp", "hum") else L_TWIN)
        return {"severity": sev, "category": cat, "channel": ch[0],
                "channel_name": NAMES[ch[0]] + (f" (probe {v['probe'] + 1} of 3)" if v.get("probe") is not None else ""), "all": ch,
                "topic": ev["topic"], "publisher": ev["publisher"], "obs": v["obs"], "twin": v["twin"], "z": v["z"],
                "unit": UNITS[ch[0]], "integrity": ev["integrity"], "text": why, "stage": layer, "layer": layer}

    def _reject_alert(self, ev, cat, text, stage):
        return {"severity": "warning", "category": cat, "channel": None, "channel_name": "whole packet", "all": [],
                "topic": ev["topic"], "publisher": ev["publisher"], "obs": None, "twin": None, "z": None, "unit": "",
                "integrity": ev["integrity"], "text": text, "stage": stage, "layer": stage}

    # ------------------------------------------------------------------ packet-level layers
    def _extra_alert(self, ev, layer, cat, sev, text):
        return {"severity": sev, "category": cat, "channel": None, "channel_name": "whole packet", "all": [],
                "topic": ev["topic"], "publisher": ev["publisher"], "obs": None, "twin": None, "z": None, "unit": "",
                "integrity": ev["integrity"], "text": text, "stage": layer, "layer": layer}

    def _payload_alert(self, ev, t):
        """Old sensor values wearing a fresh sequence number and timestamp (replay with a rewritten header)."""
        key = tuple(sorted((k, tuple(v) if isinstance(v, list) else v) for k, v in t.items() if k not in ("pwm_duty_us", "pwm_period_us")))
        hist = list(self.ph)
        hit = bool(hist) and key != hist[-1] and key in hist[:-1]
        self.ph.append(key)
        if not hit:
            return None
        return self._extra_alert(ev, L_PAYLOAD, "Replayed payload: old values in a new signed packet", "critical",
                                 "This exact set of sensor values was already received earlier, but the packet carries a fresh sequence "
                                 "number and timestamp. A live sensor never repeats every reading to the last digit, so old data is being resent.")

    def _arrival_alert(self, ev, now, board_ms):
        """Packets arriving later than the learned gap between board clock and host clock (delay attack or bad network)."""
        off = now * 1000.0 - board_ms
        if self.arr_base is None:
            self.arr_cal.append(off)
            if len(self.arr_cal) >= ARRIVAL_N:
                self.arr_base = sorted(self.arr_cal)[len(self.arr_cal) // 2]
            return None
        late = (off - self.arr_base) / 1000.0
        ev["late_s"] = round(late, 3)
        if late > ARRIVAL_THRESH_S:
            self.arr_consec += 1
        else:
            self.arr_consec = 0
            if abs(late) < ARRIVAL_THRESH_S / 2:           # follow slow clock drift, never a delay
                self.arr_base += 0.02 * (off - self.arr_base)
        if self.arr_consec < 2:
            return None
        return self._extra_alert(ev, L_ARRIVAL, "Delayed packets", "warning",
                                 f"This packet arrived {late:.1f} s later than its board timestamp predicts. The signature and the values are "
                                 "fine, so only the timing gives it away. Either the network is slow or an attacker is holding messages back.")

    def _loss_alert(self, ev):
        """Sequence-number gaps. Says packets are missing, never why."""
        n = len(self.loss)
        if n < 10 or not any(list(self.loss)[-5:]):
            return None
        miss = sum(self.loss)
        rate = miss / (miss + n)
        if rate < LOSS_ALERT:
            return None
        return self._extra_alert(ev, L_LOSS, "Packet loss: cause undetermined", "warning",
                                 f"{miss} packets are missing out of the last {miss + n}. A weak network, a broker problem or an attacker "
                                 "dropping messages would all look like this. The packets that do arrive still pass every other check.")

    def _finish(self, ev, status, alert=None):
        ev["status"] = status
        self.counts[status] += 1
        ev["counts"] = dict(self.counts)
        if alert is not None:
            ev["alert"] = alert
            if alert["layer"] not in ev["layers"]:
                ev["layers"].append(alert["layer"])
        self.last_event = ev
        return ev


# ---------------------------------------------------------------------- server plumbing
class App:
    def __init__(self, args):
        self.args = args
        self.twin = Twin()
        self.mon = Monitor(self.twin, args.tare_seconds, args.mass_seconds, dtbatch.load_keys(args.keys), args.temp_right_index)
        self.replay_state = {"playing": False, "run": None, "runs": []}
        self.clients = set()
        self.queue = None
        self.loop = None
        self.broker_up = False
        self.mqtt = None
        self.log_f = None
        self.log_w = None
        self.relay_state = {"mode": "unknown"}

    def hello(self):
        return {"type": "hello", "condition": self.mon.condition, "tolerance": self.twin.tolerance,
                "channels": CHANNELS, "names": NAMES, "units": UNITS,
                "thresholds": {"z": Z_SUSPICIOUS, "window": WINDOW, "advisory": WINDOW_ADVISORY, "consec": CONSEC_ALERT},
                "relay": self.relay_state, "source": self.mon.source, "key_mode": "test" if dtbatch.is_test_keys(self.args.keys) else "custom", "replay": self.replay_state, "cal_n": CAL_N, "tare": self.mon.tare_info(), "baseline": {k: list(v) for k, v in self.mon.baseline.items()},
                "topic": self.args.topic, "broker": f"{self.args.broker}:{self.args.port}"}

    # MQTT (background thread)
    def start_mqtt(self):
        a = self.args
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"live-server-{os.getpid()}")
        if a.ca:
            c.tls_set(ca_certs=a.ca, tls_version=ssl.PROTOCOL_TLSv1_2)
            if a.insecure_tls:
                c.tls_insecure_set(True)

        def on_connect(cl, ud, flags, rc, props=None):
            self.broker_up = (rc == 0)
            if rc == 0:
                cl.subscribe([(a.topic, 0), (common.TOPIC_RELAY_STATUS, 0), (common.TOPIC_REPLAY_STATUS, 0)])
                print(f"[mqtt] connected to {a.broker}:{a.port}, subscribed to {a.topic}")

        def on_disconnect(cl, ud, flags, rc, props=None):
            self.broker_up = False
            print("[mqtt] disconnected")

        def on_message(cl, ud, msg):
            self.loop.call_soon_threadsafe(self.queue.put_nowait, (msg.topic, msg.payload.decode("utf-8", "replace")))

        c.on_connect, c.on_disconnect, c.on_message = on_connect, on_disconnect, on_message
        c.reconnect_delay_set(1, 5)
        c.connect_async(a.broker, a.port, keepalive=30)
        c.loop_start()
        self.mqtt = c

    def open_log(self):
        os.makedirs(os.path.join(HERE, "logs"), exist_ok=True)
        path = os.path.join(HERE, "logs", f"session_{datetime.now():%Y%m%d_%H%M%S}.csv")
        self.log_f = open(path, "w", newline="")
        self.log_w = csv.writer(self.log_f)
        self.log_w.writerow(["host_time", "seq", "board_ms", "status", "integrity", "fresh", "load_kg", "position", "pwm",
                             "strain_left", "strain_right", "accel_rms_g", "temp_c", "humidity",
                             "z_left", "z_right", "z_accel", "z_temp", "alert", "layers", "relay"])
        print("[log]", path)

    def log(self, ev):
        ch = ev["channels"]
        z = lambda k: round(ch[k]["z"], 2) if k in ch and ch[k]["z"] is not None else ""
        raw = ev.get("raw", {})
        self.log_w.writerow([datetime.fromtimestamp(ev["wall"]).strftime("%H:%M:%S.%f")[:-3], ev["seq"], ev["board_ms"],
                             ev["status"], ev["integrity"], ev["fresh"], ev["condition"]["load_kg"],
                             ev["condition"]["position"], ev["condition"]["pwm"], raw.get("strain_left", ""),
                             raw.get("strain_right", ""), raw.get("accel_rms_g", ""), raw.get("temperature_c", ""),
                             raw.get("humidity", ""), z("strain_left"), z("strain_right"), z("accel"), z("temp"),
                             ev["alert"]["category"] if ev["alert"] else "", "; ".join(ev["layers"]), ev.get("relay") or ""])
        self.log_f.flush()

    async def broadcast(self, obj):
        msg = json.dumps(obj)
        for ws in list(self.clients):
            try:
                await ws.send_str(msg)
            except Exception:
                self.clients.discard(ws)

    async def pump(self):
        while True:
            topic, payload = await self.queue.get()
            if topic == common.TOPIC_REPLAY_STATUS:
                try:
                    self.replay_state = json.loads(payload)
                except ValueError:
                    continue
                st = self.replay_state
                if self.mon.source == "recorded" and st.get("playing") and st.get("condition") and st["condition"] != self.mon.condition:
                    self.mon.set_condition(st["condition"])      # the recorded run says what load it carries
                await self.broadcast(self.hello())
                continue
            if topic == common.TOPIC_RELAY_STATUS:
                try:
                    self.relay_state = json.loads(payload)
                except ValueError:
                    continue
                await self.broadcast({"type": "relay", **self.relay_state})
                continue
            ev = self.mon.process(topic, payload)
            if ev is None:                      # a packet from the data source that is not selected
                continue
            ev["relay"] = self.relay_state.get("mode")
            self.log(ev)
            await self.broadcast(ev)

    async def heartbeat(self):
        while True:
            await asyncio.sleep(1.0)
            age = None if self.mon.last_wall is None else round(time.time() - self.mon.last_wall, 1)
            await self.broadcast({"type": "status", "broker_up": self.broker_up, "age": age, "counts": self.mon.counts,
                                  "baseline": {k: list(v) for k, v in self.mon.baseline.items()},
                                  "calibrating": [k for k in ("temp", "hum") if k not in self.mon.baseline
                                                  and self.mon.cal[k]], "condition": self.mon.condition,
                                  "tare": self.mon.tare_info(), "source": self.mon.source})

    # web
    async def index(self, request):
        return web.FileResponse(os.path.join(HERE, "dashboard", "index.html"))

    async def ws(self, request):
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        self.clients.add(ws)
        await ws.send_str(json.dumps(self.hello()))
        async for m in ws:
            if m.type != WSMsgType.TEXT:
                continue
            try:
                cmd = json.loads(m.data)
            except ValueError:
                continue
            kind = cmd.get("type")
            if kind == "condition" and self.mon.source == "recorded":
                await self.broadcast(self.hello())             # a recorded run fixes its own condition
            elif kind == "source":
                src = cmd.get("source")
                if src in ("live", "recorded"):
                    changed = src != self.mon.source
                    self.mon.set_source(src)
                    if src == "recorded":
                        if not changed:
                            self.mon.reset_stream()
                        run = cmd.get("run") or (self.replay_state.get("runs") or [{}])[0].get("id")
                        if self.mqtt is not None and run:
                            self.mqtt.publish(common.TOPIC_REPLAY_CTL, json.dumps({"cmd": "play", "run": run}), qos=1)
                    elif self.mqtt is not None:
                        self.mqtt.publish(common.TOPIC_REPLAY_CTL, json.dumps({"cmd": "stop"}), qos=1)
                    await self.broadcast(self.hello())
            elif kind == "masscheck":
                self.mon.masscheck(self.relay_state.get("mode"))
                await self.broadcast(self.hello())
            elif kind == "condition":
                self.mon.set_condition(cmd)
                if self.mqtt is not None:     # a stand-in rig follows the selector; the real rig ignores this topic
                    self.mqtt.publish(common.TOPIC_RIG, json.dumps(self.mon.condition), qos=1, retain=True)
                await self.broadcast(self.hello())
            elif kind == "calibrate":
                self.mon.calibrate()
                await self.broadcast(self.hello())
            elif kind == "tare":
                self.mon.tare(self.relay_state.get("mode"))
                await self.broadcast(self.hello())
            elif kind == "control" and self.mqtt is not None and isinstance(cmd.get("payload"), dict) and cmd["payload"].get("mode"):
                self.mqtt.publish(common.TOPIC_CONTROL, json.dumps(cmd.get("payload", {})), qos=1)
                print("[control]", cmd.get("payload"))
        self.clients.discard(ws)
        return ws

    async def on_startup(self, app):
        self.loop = asyncio.get_running_loop()
        self.queue = asyncio.Queue()
        self.open_log()
        self.start_mqtt()
        app["tasks"] = [asyncio.create_task(self.pump()), asyncio.create_task(self.heartbeat())]

    async def on_cleanup(self, app):
        for t in app["tasks"]:
            t.cancel()
        if self.mqtt:
            self.mqtt.loop_stop()
        if self.log_f:
            self.log_f.close()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--broker", default="127.0.0.1")
    p.add_argument("--port", type=int, default=1883)
    p.add_argument("--topic", default=common.TOPIC_MONITOR, help="topic to monitor (default: the relay's output)")
    p.add_argument("--http-port", type=int, default=8080)
    p.add_argument("--keys", help="CpE-1 keys.json (host/secrets/keys.json) to verify the firmware's HMAC. Default: a TEST key (dt_test_keys.json)")
    p.add_argument("--temp-right-index", type=int, default=2, help="which of the board's 3 temperature probes (0-2) is next to the right load cell")
    p.add_argument("--tare-seconds", type=float, default=TARE_S, help="seconds of empty-bridge data for the daily zero")
    p.add_argument("--mass-seconds", type=float, default=MASS_S, help="seconds of data for the known-mass check")
    p.add_argument("--host", default="0.0.0.0", help="bind address for the dashboard (0.0.0.0 = reachable from other computers)")
    p.add_argument("--ca", help="CA certificate to use MQTT over TLS (port 8883)")
    p.add_argument("--insecure-tls", action="store_true", help="skip hostname check (self-signed demo certs)")
    args = p.parse_args()
    app_state = App(args)
    app = web.Application()
    app.router.add_get("/", app_state.index)
    app.router.add_get("/ws", app_state.ws)
    app.on_startup.append(app_state.on_startup)
    app.on_cleanup.append(app_state.on_cleanup)
    print(f"[web] dashboard at http://localhost:{args.http_port}  (other computers: http://<this-computer-ip>:{args.http_port})")
    web.run_app(app, host=args.host, port=args.http_port, print=None)


if __name__ == "__main__":
    main()
