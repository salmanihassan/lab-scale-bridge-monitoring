# How the dashboard works, and how to run everything

## 1. What runs

    CC3220SF board -> Mosquitto broker -> attack relay -> monitor (web server) -> dashboard in a browser
                      (mosquitto)         (mitm_relay.py)  (live_server.py)       http://localhost:8080

`run_demo.sh` starts the broker, relay, monitor and the recorded-run player on one laptop.

## 2. One-time setup

From the folder that holds `demo_live/` and the weekly scripts (`Research/` on the author's machine, `FA2026-CpE2/` in the
lab repository):

    python3 -m venv cpe2_env
    cpe2_env/bin/pip install -r CpE2_Final_Report/requirements.txt
    brew install mosquitto

`run_demo.sh` uses `~/Documents/Research/cpe2_env/bin/python3` unless you set `PY`:

    PY="$PWD/cpe2_env/bin/python3" demo_live/run_demo.sh

ME-2 data (needed for the analyses and for recorded runs) must be reachable as `lab-scale-bridge-monitoring/` in that same
folder. Inside a clone of the lab repository, from `FA2026-CpE2/` (the data folders must be checked out):

    ln -s .. lab-scale-bridge-monitoring

Keys: to verify the real board, put CpE-1's `keys.json` in `demo_live/secrets/` (private file, never commit it). Without it
the tools create and use a TEST key, and the real board's packets will show "HMAC invalid".

## 3. Run the demo

| Goal | Command |
| --- | --- |
| Rehearse with no hardware (stand-in rig) | `demo_live/run_demo.sh --sim` |
| Real board | `demo_live/run_demo.sh` |
| Stop everything | `pkill -f 'mosquitto -c mosquitto_demo.conf\|mitm_relay\|live_server\|sim_bridge\|replay_node'` |

Then open http://localhost:8080. Another device on the same network can use `http://<laptop address>:8080`.

### Network for the real board
1. Laptop and board on the same 2.4 GHz network. A phone hotspot needs its compatibility mode; the board cannot join 5 GHz.
2. Find the laptop's address: `ipconfig getifaddr en0`.
3. If that prints nothing on a hotspot, set a manual address (macOS: System Settings > Wi-Fi > Details > TCP/IP).
   On an iPhone hotspot: address 172.20.10.10, mask 255.255.255.240, router 172.20.10.1. Check no other device has it.
   Set it back to "Using DHCP" afterwards, or other networks stop working.
4. The board's broker address must be that laptop address, port 1883, in CpE-1's plain build (stage 2a: login and HMAC,
   no TLS). Changing the address means rebuilding and reflashing. Re-running CpE-1's key setup script makes new keys.
5. The demo broker accepts anonymous clients. Use it only on an isolated lab network.
6. Watch the board connect: `tail -f demo_live/logs/mosq.out`

## 4. The dashboard, panel by panel

**Top status bar.** The test condition the twin assumes, broker connection, twin state, security state and age of the last
packet. The badge on the right says where the data comes from:

| Badge | Meaning |
| --- | --- |
| LIVE | Real packets from the live server |
| RECORDED | A saved ME-2 run being replayed. Not live hardware |
| SIMULATED PREVIEW | The page cannot reach the server and is making up its own data. Never present this as real |
| CONNECTING / SERVER DOWN | No server connection |

**Live System View.** Six boxes follow a packet: sensors, microcontroller, broker, network path (what the relay is doing),
twin and security (verdict), dashboard. Below is the bridge drawing: two load cells, three temperature probes, the
accelerometer on the vibration motor, and the test mass. The ring on a sensor is green while it matches expectations and
changes color when that sensor is flagged. Some captions are outdated: they mention an Arduino MKR1000 and a TLS link.
The 2 and 5 November demos used the CC3220SF over plain MQTT.

**Digital Twin vs. Observed.** Pick a sensor tab. Blue is what the twin expects, orange is what arrived, the shaded band
is plus or minus 2 tolerances, and the z-score is the difference in tolerances. The real board has no humidity sensor.

**Data source.** *Live board* shows the rig. *Recorded ME-2 run* replays a real run from the drop-down as device
REPLAY_NODE. Use it as the fallback when the board is down. Attacks work on both.

**Demo: attacker on the network.** Each button tells the relay how to alter packets. An attack stays on until another
button is pressed. Press **Honest network** to stop, and wait about 10 packets before the next attack.

| Button | What the relay does | Layer meant to catch it |
| --- | --- | --- |
| Honest network | Forwards everything unchanged | none |
| Tamper in transit | Changes one character in about half the packets, no re-signing | Encryption / tag (rejected) |
| Replay old data | Resends old packets unchanged | Receiver freshness (rejected) |
| Drop packets | Drops about 40% | Sequence gaps |
| Delay packets / Burst delay | Holds each packet 2 s / releases 3 s of packets together | Arrival timing |
| Spoof load cell R | Adds 150,000 counts and re-signs with the key | Digital twin residual |
| Calibration error (R) | Multiplies the right cell by 1.3 and re-signs | Digital twin residual |
| Freeze sensors | Repeats the same samples and re-signs | Load-freeze detector |
| Replay, fresh header | Old sensor samples in a current, signed header | Payload history |
| Load-cell lead off (fault) | Sets the right cell to zero and re-signs (software stand-in) | Sensor-fault check |

The re-signing buttons assume the attacker has stolen the key. On a real bridge with a known mass, the calibration error
is much easier to see with the mass on.

**Cyber-Physical Alert Panel.** Shows the latest alert: which layer caught it, which channel, the received value, the
twin's expectation, the score, and whether the signature was valid. It reports evidence, not a verdict: a real physical
change, a fault or a wrong condition entry can raise the same alert.

**Scorecard.** One row per attack button press: packets seen, how soon the first alert came, which layers fired. Alerts on
the honest network are counted separately as false alarms (the first packets after an attack are excluded).

**Test condition.** Tell the twin what is really on the bridge: load, position and motor. Selecting a load that is not
there produces alerts, because the readings no longer match.
- **Set zero (empty bridge):** bridge empty, motor off, relay honest; takes about 30 s. Do this every session and after
  anyone touches or re-tapes the load cells. It is refused during an attack, with a load selected, or if the reading is
  more than 3 tolerances from the twin's empty-bridge level.
- **Check with known mass:** place the mass, select it here, press the button. The twin's mass estimate should be within
  0.06 kg.
- **Learn temperature baseline:** relearns the temperature baseline. Use it if the room temperature has drifted.

**Live MQTT Traffic.** Every packet with its publisher, values, signature result and status (Normal, Suspicious,
Rejected). The table keeps the newest 300 rows. **Export CSV** saves everything this page has received; **Clear** empties
the view. The server also logs every packet to `demo_live/logs/session_<date>_<time>.csv`.

## 5. A normal session
1. Start the stack, open the dashboard, choose Live board.
2. Wait for LIVE, "HMAC valid" and about one packet per second.
3. Set zero. If you have a mass, run the known-mass check.
4. Run the attack buttons one at a time with Honest network in between.
5. Show the scorecard. Export the CSV. Stop the stack.

## 6. Troubleshooting
| Symptom | What to check |
| --- | --- |
| No packets; no board line in `logs/mosq.out` | Wi-Fi band, laptop address in the firmware, port 1883, board reflashed |
| HMAC invalid on every packet | Key file and flashed firmware come from different key generations |
| Malformed payload on every packet | Schema differs from dt-batch/1.1 or 1.2 |
| Page says RECORDED and the board is ignored | Click Live board |
| Steady load-cell alerts with nothing happening | Zero not set, or the mounting changed |
| Many accelerometer alerts | Bench being bumped; a known weakness of the current threshold |
| Temperature alerts after a while | Room temperature drifted; Learn temperature baseline |
| Port already in use | Stop old processes with the pkill command above |

## 7. Run the tests, analyses and report scripts

| What | Command (from the folder that holds `demo_live/`) |
| --- | --- |
| Packet and monitor tests (41 checks) | `cd demo_live && ../cpe2_env/bin/python3 test_dt_unit.py` |
| Whole-pipeline test (46 checks; starts its own broker) | `cd demo_live && ../cpe2_env/bin/python3 test_pipeline.py` |
| Twin and features (Week 3) | open `Week3_FeatureEngineering_TwinReferenced.ipynb` and run all |
| Baselines (Week 4) | `Week4_Baseline_Models.ipynb`, `Week4b_FallData_Baselines.ipynb` |
| Unsupervised, neural, selection (Weeks 5 to 7) | `Week5_...ipynb`, `Week6_...ipynb`, `Week7_Model_Selection.ipynb` |
| Explainability (Week 8) | `cpe2_env/bin/python3 Week8_Explainability.py` |
| Survivability (Week 9) | `cpe2_env/bin/python3 Week9_Survivability.py` |
| Report analyses | `cpe2_env/bin/python3 CpE2_Final_Report/scripts/report_analysis.py --research "$PWD" --out "$PWD/CpE2_Final_Report"` |
| Confusion matrices, demo-log and cost figures | `cpe2_env/bin/python3 CpE2_Final_Report/scripts/combined_analysis.py --research "$PWD" --out "$PWD/CpE2_Final_Report"` |
| Clean-folder reproduction check | `cpe2_env/bin/python3 CpE2_Final_Report/scripts/reproduce.py --research "$PWD" --work <new empty folder>` |

The Week 4 to 8 work on temperature and humidity needs CpE-1's dataset `Fall_CpE1_W04_StaticSpoofing.csv`, which is not
in this folder in the repository. Get it from CpE-1 and place it next to the weekly scripts. The Week 1 to 3 notebooks that
use the Spring packet log need `Fall_CpE2_LabeledDataset_Week11_FaultInjection.csv` the same way.

The sensor board's build and flash steps are CpE-1's: `FA2026-CpE1/cc3220_wifi_daq/README.md`.
