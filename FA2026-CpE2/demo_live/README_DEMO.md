# Live bridge demo: two rooms

```
 ROOM A (bridge rig)                         ROOM B (this laptop)
 load cells + accel + temp                   Mosquitto broker :1883
   -> CC3220SF  --WiFi-->  cc32xx/telemetry ->  mitm_relay (attacker) -> cc32xx/monitor
                                                  -> live_server (twin + security checks, :8080)
                                                  -> dashboard in the browser
```

## Run (Room B laptop)
```
pip install -r requirements.txt        # or use ~/Documents/Research/cpe2_env
./run_demo.sh --sim                    # --sim = built-in fake rig, for rehearsal
open http://localhost:8080
```
Drop `--sim` when the real rig is publishing. Automated check of the whole path: `python3 test_pipeline.py` (16 checks).

## Network checklist
1. Laptop and the rig on the **same WiFi** (a phone hotspot or a router you control is safest; campus WiFi often blocks device-to-device traffic).
2. Laptop IP: `ipconfig getifaddr en0`. The rig's firmware broker address must be that IP, port 1883.
3. macOS firewall: allow incoming connections for `mosquitto` (System Settings > Network > Firewall) or turn the firewall off for the demo.
4. Test from the rig room: `mosquitto_pub -h <laptop-ip> -t test -m hi`. Test on the laptop: `mosquitto_sub -t '#' -v` shows the rig's packets.
5. Port 1883 is plain MQTT; the packets themselves are still AES-encrypted and HMAC-signed. TLS (8883) works with `live_server.py --ca ...`.
6. If the laptop IP changes (new WiFi), the rig must be re-pointed. Use a fixed/reserved IP or a hotspot with a stable address.

## What the rig must send (schema 1.2.0, needs team sign-off)
Same topic, AES-128-ECB hex of the JSON as today, plus three signed fields in `telemetry`:
`strain_left`, `strain_right` (HX711 counts) and `accel_rms_g`. Signed string:
`device|seq|timestamp_ms|temp(.1f)|hum(.1f)|strain_left|strain_right|accel_rms_g(.4f)`.
Reference implementation: `common.py` (`make_packet`). Until that firmware exists, the dashboard shows temperature and
humidity checks only if schema 1.0.0/1.1.0 packets are sent.

## Dashboard use
- **Test condition**: tell the twin the weight/position/motor state so expected values follow it.
- **Set zero (empty bridge)**: do this first thing each day, bridge empty, honest network. It measures that day's load-cell zero (the zero moves by roughly 7,000-50,000 counts between days) and tightens the twin's tolerance (right cell 35,238 -> 28,757 counts). It refuses if a weight is on, the relay is attacking, or the reading is more than 3 tolerances from the twin's empty level.
- **Learn temperature baseline**: re-learns normal temperature/humidity (about 15 packets).
- **Attacker buttons** drive `mitm_relay.py`: spoof load cell R (signed +150,000 counts), freeze, replay, drop.
- If the server is not running the page falls back to a clearly labelled SIMULATED PREVIEW and switches to LIVE when the server appears.
- Page order, top to bottom: chain (sensors > CC3220SF > WiFi > broker > network path > twin + security > dashboard), big bridge drawing, twin-vs-observed graph, attacker buttons, alert panel, test condition, MQTT traffic.
- **Export CSV** (icon in the Live MQTT Traffic header) downloads every packet this page has received: raw values, twin expectation, tolerance, z-score and verdict for all five channels. The server also logs every packet to `logs/session_*.csv`.

## Attack buttons and the scorecard (added 2026-10-27, for the live demo plan)

| Button | Relay mode | What it does | Layer that should answer |
|---|---|---|---|
| Spoof load cell R | offset | +150,000 counts, re-signed | Digital twin residual |
| Freeze sensors | freeze | repeats the last strain/accel values | Load-freeze detector |
| Replay old data | replay | resends old packets verbatim | Receiver freshness |
| Drop packets | drop | discards ~40% | Receiver freshness (sequence gaps) |
| Tamper in transit | tamper | flips one character, no re-sign | Encryption / tag |
| Calibration error (R) | scale | load cell R x1.3, re-signed | Digital twin residual |
| Replay, fresh header | freshreplay | old values, new seq/timestamp, re-signed | Payload history |
| Delay packets | delay | holds every packet 2 s (max 20 s) | Arrival timing |
| Burst delay | burst | holds a batch 3 s, releases at once | Arrival timing |
| Load-cell lead off (fault) | fault | load cell R reads 0, re-signed. A stand-in for a physical fault, not an attack | Sensor-fault check |

Every alert names the layer that fired ("Caught by"). The Scorecard panel is built from those alerts: one row per button press, with packets seen, packets until the first alert, and the layers that fired. Alerts on an honest network are counted separately; the 10 packets after an attack ends are not counted because the windowed statistic still holds attacked values.
The session CSV and the exported CSV have `layers` and `relay_mode` columns.
Temperature/humidity baseline spread is floored at the Week 7 tolerances (0.5083 degC, 1.5143 %RH). The old 0.15 / 0.8 floors false-alarmed on normal drift.
Original files from before this change are in `backup_pre_plan/`.

## Plan B: recorded ME-2 runs (added 2026-10-28)

`replay_node.py` plays a real ME-2 run (raw 100 Hz CSV) as signed packets at real speed under the device ID `REPLAY_NODE`.
`run_demo.sh` starts it automatically (it stays idle). In the dashboard, **Data source** -> *Recorded ME-2 run* picks a run; the page
shows an orange RECORDED banner and a RECORDED badge, the run sets its own load/position/motor condition, and the monitor ignores the
live board until you switch back. Every attack button works on the recorded stream because the relay sits in front of both.

- Runs are listed in `replay_runs.json`, built by `build_replay_manifest.py` (needs the ME-2 data on this Mac). Conditions come from the
  twin refit's relabelling, so a run is labeled by what its data says. Six runs are kept because they play with no false flags
  (9/18 0.5 kg center and right, 9/25 0.25 kg center and right, 0.5 kg left and center with the motor on). 9/18 T0176 (1 kg left) and 9/25 T0185 (0.25 kg left)
  flag the accelerometer on about 10% of packets, so they are left out.
- The recordings have no humidity channel, so none is sent (the dashboard shows "-"). A few NaN accelerometer samples are dropped; a window with no valid sample omits the field.
- Runs last about 33 s. At the end the player restarts with sequence number 1, which the monitor sees as a reboot (clean sessions look identical on replay from session start: the known gap in the demo plan).
- Packet interval defaults to 0.205 s (the CC3220 firmware rate). `replay_node.py --interval` changes it.

## Zero, known-mass check and silent sensors (added 2026-10-28)

- **Set zero** now measures 30 s of empty-bridge data (`live_server.py --tare-seconds`, minimum 8 packets).
- **Check with known mass**: with the 0.5 kg mass on the bridge and the matching load and position selected, the monitor reads 10 s of data (`--mass-seconds`),
  asks the twin what mass it sees (inverse of the lookup, using the cell(s) that the mass moves) and reports the error. Right within 0.06 kg.
  Only on the live board and an honest network. The twin cannot read a mass at the far cell, so it uses the near cell(s).
- A refused second zero no longer discards a finished one (`zeroed` is tracked separately).
- **Field check**: a sensor field that was arriving and stops, or arrives as NaN/inf, raises "Sensor data missing" (layer "Field check") and shows "no data" on the sensor row.
  The Week 9 scenario "sensor silent" went from 0% detected to 100% in 1 packet.
- The relay ignores malformed control messages (an empty one used to crash it).

## Bridge drawing matches the rig (2026-10-28)

Three temperature sensors sit under the beam (left end, middle, right end), and the ADXL345 accelerometer sits on top of the vibration motor,
which is bolted to the beam (both shake with it when the motor is on). The packet still carries one temperature value, so the three
temperature markers share one status ring and the reading is shown once (under the middle sensor). Backup of the earlier layout:
`backup_pre_plan/index.template.before_sensor_layout.html`.

## CpE-1's CC3220SF firmware: dt-batch/1.1 (added 2026-10-29)

The real firmware (repo `salmanihassan/lab-scale-bridge-monitoring`, `FA2026-CpE1/cc3220_wifi_daq`) publishes **one signed JSON message per second
holding 100 samples at 10 ms** on `bridge/CC3220SF_NODE_01/batch`: raw accelerometer counts, both HX711 load cells, three DS18B20 temperatures,
`boot_id` + `seq`, and an HMAC-SHA256 over every byte before `,"mac":"`. It is **not** AES-encrypted (TLS protects the link). `dtbatch.py` implements the
format; the monitor, the stand-in rig (`sim_bridge.py`), the recorded-run player and the attack relay all speak it now. The older schema 1.2.0 packet
still works (`sim_bridge.py --legacy`, and the Week 9 harness).

**Key.** The firmware's HMAC key is generated by CpE-1's `dt_setup_security.py` into `host/secrets/keys.json` (never in git). Until it is shared, everything
signs and verifies with a **TEST key** in `dt_test_keys.json` (same layout). To use the real one, ask Olu for `keys.json` privately and run
`DT_KEYS=/path/to/keys.json ./run_demo.sh` (or `--keys` on each program). Never commit it or paste it in chat. The dashboard says "Signed with the TEST key" until then.
The recorded-run player always uses its own test key (it never poses as the board).

What the monitor does with a batch: format check, key lookup, HMAC over the exact bytes received, then boot/seq freshness (a boot that was replaced is refused for good,
as in CpE-1's receiver), then it reduces the batch to load-cell medians, the z-axis dynamic RMS (gravity removed) and the three temperatures, and compares them with the twin and
per-probe baselines. Once an authentic packet fixes the stream's format, the other format is refused (FORMAT_LOCKED): the legacy HMAC key is public, so accepting it
mid-stream would let anyone reset freshness and baselines.

**Assumptions to confirm with CpE-1:** `l1` = left load cell and `l2` = right (`dtbatch.reduce`); temperature probe order is left end, middle, right end, with probe 3 next to the right
load cell (`--temp-right-index`, default 2). **Not covered yet:** their broker's MQTT logins/ACL and TLS (port 8883): the relay and server are plain MQTT clients, so a demo on their
secured broker needs extra broker users (the relay needs to read `bridge/#` and write another topic) or stage 2a (plain, 1883). Sample-level checks (late slots, accelerometer
failures in `diag`, HX711 `l*_new` markers) are not used yet. The README's own gap applies: a replay of a boot the monitor never saw is accepted once.

Tests: `test_dt_unit.py` (adapter, no broker, 41 checks) and `test_pipeline.py` (end to end, 46 checks).

### Real key installed (2026-10-29)
CpE-1's `keys.json` (kid `k20261029-c658`, device `CC3220SF_NODE_01`) is copied to `secrets/keys.json` (folder 0700, file 0600, listed in `.gitignore`).
Every tool now picks the key in this order: `--keys`, `$DT_KEYS`, `secrets/keys.json`, else the TEST key. The dashboard stops saying "Signed with the TEST key".
The recorded-run player still uses its own test key. Only `keys.json` was copied; `secrets.h` (the firmware's copy of the same key) is not needed here.
Rotating: `py host\dt_setup_security.py --force` on CpE-1's side, reflash the board, then replace `secrets/keys.json`.
