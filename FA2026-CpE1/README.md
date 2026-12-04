# Fall 2026 CpE-1: cyber-attack modeling, dataset generation and the Wi-Fi sensor node

CpE-1 builds the attack taxonomy, the labeled attack datasets and the CC3220SF firmware that streams the bridge's real sensors to the digital twin over secured MQTT. CpE-2 owns the live twin, the detection dashboard and the demo pipeline (`../FA2026-CpE2/demo_live`).

Status as of Nov 28, 2026. Nothing has been run on hardware since the Nov 5 demo.

## What is in this folder

| Folder | What | Status |
|---|---|---|
| [`cc3220_wifi_daq/`](cc3220_wifi_daq/README.md) | Wi-Fi node firmware 0.3.0 (accelerometer, two load cells, three temperatures, vibration motor) sending signed `dt-batch/1.2` packets over MQTT, plus the Python receiver, security setup, capture tools and tests | Ran the Nov 5 demo. Latest firmware and host changes are **not committed** |
| [`cc3220_stream_daq/`](cc3220_stream_daq/README.md) | USB serial stream firmware for wiring and calibration checks | Built and run on hardware Oct 26 to 27 |
| [`twin/`](twin/README.md) | Static load-cell twin v1.0.0 (Python) | Kept for reference. Does not match the current rig. CpE-2's twin v2 is the live one |
| [`Week_4/`](Week_4/README.md) | A1 static sensor spoofing datasets | Delivered |
| [`Week_6/`](Week_6/README.md) | A2 replay datasets | Delivered |

## Hardware milestones

| Date | Milestone |
|---|---|
| Oct 26 | ADXL345 passes on the CC3220SF. Stream firmware runs all six sensor channels at 3V3 |
| Oct 27 | 3V3 calibration check. Wi-Fi stage 1 (plain MQTT): 111 packets, 0 missing |
| Oct 29 | Stage 2b (TLS 1.2, per-client logins and ACL, HMAC-SHA256 on every batch): 30-minute run with 1,813 packets and 0 rejections. Security self-test stops 8 of 8 attacker moves |
| Oct 30 | Vibration motor driven from the board, 10 runs from motor off to PWM 255 |
| Nov 2 | Two Capture A attempts and a dashboard feed test. Board rebuilt as stage 2a for the demo |
| Nov 5 | Live demo on stage 2a (login and HMAC, no TLS), motor off. Third boot ran about 15 minutes with 857 batches published and 0 publish errors |

## Weekly work

Only Weeks 4 and 6 and the twin code are in this repo. The rest, including every weekly report, is in the CpE-1 working folder on the CpE-1 laptop (`Fall 2026/work/`).

| Week | Topic | In repo |
|---|---|---|
| 1 and 2 | System understanding memo, attack taxonomy v1.0.0, labeling scheme | No |
| 3 | Clean baseline dataset on the Spring packet path (680 verified packets) | No |
| 4 | A1 static spoofing, packet and physical tracks | `Week_4/` |
| 5 | Twin v1.0.0 and dynamic spoofing | Twin code in `twin/`, datasets no |
| 6 | A2 replay | `Week_6/` |
| 7 | A3 delay and packet manipulation. Harness built, dry run only, waits on a clean capture | No |
| 8 | A4 timing disruption on ME-2's physical recordings | No |
| 9 | Hybrid datasets. Paused pending PI input on scope | Nothing built |
| 10 | Detectors and evaluation, CpE-2 release, proposed taxonomy v1.1.0, clean-capture spec | No |

The Week 10 detectors are threshold and rule based. No trained machine learning model has been built in CpE-1 work so far.

## Not in git

- **Uncommitted changes in `cc3220_wifi_daq/`:** firmware 0.3.0 with the motor drive and `dt-batch/1.2`, the `online` publish ordering fix, the receiver changes, `dt_capture_check.py`, `dt_capture_manifest.py`, new tests, and README updates. Until these are committed, the repo holds the Oct 29 build (`dt-batch/1.1`, no motor). `git status FA2026-CpE1` lists them.
- **Hardware captures.** `cc3220_wifi_daq/runs/` is gitignored on purpose. Every Fall capture (Oct 27 to Nov 2 runs and the Nov 2 and Nov 5 demo console logs) exists only on the CpE-1 laptop. The stream and calibration CSVs from Oct 26 to 27 are there too. Back them up before the laptop changes hands.
- **Secrets, by design.** `secrets.h`, `network_config.h` and `cc3220_wifi_daq/host/secrets/` are never committed. Only the `.example` files are.

## Open items

1. Commit the `cc3220_wifi_daq` changes so the repo matches what ran at the demo.
2. Record a clean capture. No run has passed `dt_capture_check.py` yet. The Nov 2 Capture A attempts failed only on a 1 to 2 batch board-side drop. Captures B, C and D are not recorded. Weeks 7 and 9 need this.
3. CpE-2's committed `dtbatch.py` accepts only `dt-batch/1.1`. Their local fix for 1.2 needs to be pushed.
4. Flash the firmware into the board's serial flash. It is still loaded through the debugger and is lost on a power cycle.
5. Accelerometer range is still +/-2 g and clips under strong shaking.
6. Twin v1.0.0 does not match the rig. The right load cell reads about 2.1 times more counts per kg than on Sept 4, and ME-2 has scrapped the Sept 4 batch. ME-2 should say what changed and why the batch was scrapped.
7. Temperature probe order against ME-2's left, center and right probes is still to be agreed with ME-2.
8. Vibration runs need a fixed, recorded motor mounting. Remounting changed load-cell noise about threefold.
