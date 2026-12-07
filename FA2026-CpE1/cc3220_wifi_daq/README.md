# CC3220SF Wi-Fi node: real sensor data over secured MQTT (stage 2)

The board samples the accelerometer and both load cells every 10 ms and the three temperature probes once per second, exactly like the serial stream build. It sends one second of data, 100 samples, as one MQTT message over Wi-Fi to a Mosquitto broker on your laptop. A Python receiver checks every message and writes the data to CSV.

Stage 1 sent the data as plain MQTT. Stage 2 protects the link in layers and lets the receiver prove every packet is genuine before it is used.

## Status (Dec 7, 2026)

Firmware **0.3.0**, packet format **dt-batch/1.2**. The firmware, the capture tools (`dt_capture_check.py`, `dt_capture_manifest.py`) and the motor drive are on `main`. The board-side attack injection (see "Attack injection (demo only)") is on the `attack-injection` branch. Everything in `runs\` and `runs_dec07\` is gitignored, so every hardware capture below exists only on the CpE-1 laptop.

The keys were replaced on Dec 7 (key id `k20261207-6bd3`) to add the `dt_operator` user. Runs before Dec 7 used key id `k20261029-c658` and can only be verified again with the old `keys.json`, which is kept outside the repo.

| Date | Run | Result |
|---|---|---|
| Oct 27 | Stage 1, `wifi_test1` | 111 packets, 0 missing, 0 rejected, 11,100 samples all 10 ms apart |
| Oct 29 | Stage 2b, `wifi_2b_test1` and `wifi_2b_attack1` | 28-packet smoke test accepted with 0 errors. `--inject` produced exactly bad_mac, bad_mac, replay with no injected data reaching the samples |
| Oct 29 | Stage 2b, `wifi_2b_30min` | 1,813 packets, 0 rejections. One 7.4 s hotspot stall cost 5 packets (99.7 % delivery). Every sample outside that gap was exactly 10 ms apart |
| Oct 30 | Motor, 10 runs (`motor_*`) | Drive and data path work on hardware. See "Driving the motor" |
| Nov 2 | Stage 2b, `cap_A_20261102` and `cap_A_20261102b` | 315 and 394 packets. Both fail Capture A only because the board dropped 1 to 2 batches about 75 to 90 s in (`dropped` counter). Signatures verify and the raw-log replay is byte-identical |
| Nov 2 | Stage 2b, `demotest1` | 304 packets accepted, one boot. Feed test for the CpE-2 dashboard |
| Nov 5 | Live demo, stage 2a, motor off | Broker on the hotspot laptop (172.20.10.10:1883), key id k20261029-c658. First boot: MQTT refused for about 6 minutes, then connected. Second boot: Wi-Fi did not associate. Third boot: about 15 minutes up, 857 batches published, 0 publish errors. Console logs are `runs\console_demo_20261105_*.txt` |
| Dec 7 | Stage 2a and 2b, default build (`runs_dec07\honest_*`) | 2a: 334 packets accepted, with one 4.4 s publish stall that made the board drop 4 batches (the same drop as Nov 2). 2b: 110 packets accepted, no gaps. `--inject` gave exactly bad_mac, bad_mac, replay in both |
| Dec 7 | Stage 2b, one build per attack mode (`runs_dec07\atk_*`) | offset, scale, drift, freeze, replay and suppress all behave as designed. Every attacked packet was accepted by the receiver, 0 rejections. Freeze and replay sent one `not_armed` batch first. Suppress flattened exactly the 19 batches where the bridge was pressed |
| Dec 7 | Stage 2b, live control (`runs_dec07\live_ctrl_01`) | 489 packets accepted. Every command worked, a repeated command was ignored, a malformed one was refused. Commands still worked after a 20 s broker outage. A retained command was applied from the first batch after a reboot. The truth topic carried 249 labels, the same batches as the console |

- **No run has passed a capture check yet.** The 30-minute run is a shakedown: its boot began before the receiver was started, so `dt_capture_check.py` fails it on "capture starts at the board's boot". The two Nov 2 Capture A attempts fail on the board-side drop. Captures B, C and D have not been recorded. See "Recording a capture".
- **The demo ran stage 2a** (plain TCP, login and HMAC, no TLS), built with `EXTRA_DEFS=-DDT_USE_TLS=0`. Stage 2b is the more secure build and is what the Nov 2 captures used.
- **The board-side drop is still open.** When a publish stalls for a few seconds, the board drops the batches it could not queue (Nov 2, and again on Dec 7 in stage 2a). This is not caused by the attack code, which was off in those runs.
- **CpE-2 compatibility.** CpE-2's committed `FA2026-CpE2/demo_live/dtbatch.py` now accepts `dt-batch/1.2`. CpE-2 needs the Dec 7 `keys.json` to verify packets from this firmware.
- **Firmware is still debugger-loaded.** It is gone after a power cycle, so the board needs a laptop with UniFlash beside it (see "Not in stage 2").
- **Accelerometer range is still +/-2 g.** Readings clip at -2.000 and +1.996 g.
- The C code passes a syntax check against the real SDK 7.10 headers, with TLS on and off and the motor on and off, with no errors or warnings.
- The HMAC code matches all RFC 4231 test vectors, and packets signed by the C code verify in Python.
- The host tests pass: every receiver verdict, the capture replay tests, plus full round trips through Mosquitto 2.0.18 for stage 2a and stage 2b.
- The security self-test stops 9 of 9 attacker moves against the stage 2b broker (6 of 6 for stage 2a).

## How the link is protected

| Layer | What it does | What it stops |
|---|---|---|
| **TLS 1.2** (stage 2b) | The board connects to port 8883 and checks the broker's certificate against the project CA built into the firmware. Only forward-secret AES-GCM and ChaCha20 suites are allowed. | Eavesdropping on the Wi-Fi, a fake broker, a man in the middle |
| **Logins and topic rules** | Each client has its own MQTT user and password. The ACL lets the board write only `bridge/CC3220SF_NODE_01/#` and lets the receiver only read `bridge/+/batch` and `bridge/+/status`. Anonymous clients are refused. | Strangers publishing or reading, a stolen receiver login injecting data |
| **HMAC-SHA256 on every batch** | The board signs the whole payload with a 32-byte key. The packet names the key (`kid`). | Changed or forged data anywhere on the path, including on the broker itself |
| **Replay and freshness checks** (receiver) | `boot_id` plus `seq` must move forward. Boots that were replaced are refused, even after the receiver restarts. A packet much later than the link's normal delay is refused. | Replayed packets, packets held back and released later |

The receiver writes a sample to the CSV only after all of these checks pass. Everything else is logged with a verdict.

### What it does not stop (yet)

These are worth knowing for the research write-up and the attack modelling:

- **Physical access to the board.** The HMAC key and MQTT password are in the firmware image, so anyone who can read the board's flash can recover them. The CC3220's secure file storage could hold them instead. A node with the key can sign falsified data that the receiver accepts (see "Attack injection (demo only)").
- **Replay of a whole session the receiver never saw.** The receiver remembers every `boot_id` it has seen. A recording of a boot from a time when no receiver was running would still be accepted once. A fresh value from the receiver for each session (a nonce) would close this.
- **The status topic is not signed.** Only the topic rules protect `online` and `offline`.
- **Jamming or flooding.** These show up as gaps and late packets, but software cannot prevent them.
- **The broker can read the data.** TLS protects the Wi-Fi link only. The broker is on our laptop, so this is acceptable here.
- **`ca.key` is the master key.** Whoever holds it can impersonate the broker. It stays in `host\secrets` on the laptop and is never shared.

### Three SDK details found while building this

- **The board does not check the broker's IP address in its certificate.** The SDK only checks names when it connects by host name. It connects by IP here, so the CA check is what authenticates the broker.
- **The SDK's MQTT library continues without server verification** if the TLS layer reports error -453 (connected without server verification). That happens only when no CA file is given. This build always gives one.
- **The SDK's "full" cipher list includes RC4 and static-RSA suites.** This build names its three suites explicitly, and the broker accepts only those for TLS 1.2.

## What you need

- **The stage 1 setup:** CCS 21.0.1 and SDK 7.10 under `C:\ti`, the ME-2 `cc3220_daq` folder, Mosquitto for Windows, Python 3, and `network_config.h`.
- **Two Python packages** (PowerShell, in this folder):
  ```powershell
  py -m pip install -r host\requirements.txt
  ```

## One-time setup

**1. Network settings.** Keep `network_config.h` from stage 1. Nothing in it needs to change. `DT_BROKER_PORT` (1883) is used by stage 2a, and stage 2b uses 8883.

**2. Make the keys and certificates** (PowerShell, in this folder):

```powershell
py host\dt_setup_security.py
```

It reads the broker IP and device id from `network_config.h` and writes:

| File | Used by | Secret? |
|---|---|---|
| `secrets.h` | the board firmware: HMAC key, key id, board MQTT password, CA certificate | yes |
| `host\secrets\keys.json` | the receiver: HMAC keys, MQTT passwords | yes |
| `host\secrets\ca.key`, `server.key` | CA and broker private keys | yes |
| `host\secrets\passwd`, `acl` | Mosquitto's logins (hashed) and topic rules | the hashes, yes |
| `host\secrets\mosquitto_2a.conf`, `mosquitto_2b.conf` | the two broker configurations | no |
| `host\secrets\ca.crt`, `server.crt` | certificates | no |

`secrets.h` and `host\secrets` are in `.gitignore`. Never commit them, put them in a shared OneDrive folder, or paste them into a chat. Running the script a second time does nothing unless you add `--force` (see "Changing the keys").

**3. Open port 8883 in the Windows firewall** for devices on the same network (PowerShell as administrator). The stage 1 rule for 1883 is still needed for stage 2a:

```powershell
New-NetFirewallRule -DisplayName "Mosquitto 8883 TLS (bridge DT)" -Direction Inbound -Protocol TCP -LocalPort 8883 -RemoteAddress LocalSubnet -Action Allow
```

**4. The Mosquitto Windows service stays stopped,** as in stage 1.

## Bring-up order

Do stage 2a first. It changes only the login and the signatures, so if it fails the cause is narrow. Then switch on TLS for stage 2b.

| | Stage 2a | Stage 2b |
|---|---|---|
| Build | `gmake -f makefile all EXTRA_DEFS=-DDT_USE_TLS=0` | `gmake -f makefile all` |
| Broker | `mosquitto -c host\secrets\mosquitto_2a.conf -v` | `mosquitto -c host\secrets\mosquitto_2b.conf -v` |
| Receiver | `py host\dt_receiver.py --plain --name ...` | `py host\dt_receiver.py --name ...` |
| Self-test | `py host\dt_security_check.py --plain` | `py host\dt_security_check.py` |

The makefile now rebuilds everything that depends on `secrets.h`, `network_config.h` or the 2a/2b choice, so switching between them is just a different build command.

## Every run

Use three PowerShell windows, all starting in this folder:
`FA2026-CpE1\cc3220_wifi_daq` in your clone.

**Window 1: broker** (stage 2b shown)

```powershell
& 'C:\Program Files\mosquitto\mosquitto.exe' -c host\secrets\mosquitto_2b.conf -v
```

**Window 2: receiver.** Use a new `--name` for every run:

```powershell
py host\dt_receiver.py --name wifi_2b_test1
```

**Window 3: build and flash.** Rebuild after changing code, `network_config.h` or the keys:

The build fails if Git's folders are on the PATH, so the first two lines find the repo with Git and then take Git off the PATH for this window only:

```powershell
$repo = git rev-parse --show-toplevel
$env:Path = ($env:Path -split ';' | Where-Object { $_ -notmatch '\\Git\\' }) -join ';'
& 'C:\ti\ccs2101\ccs\utils\bin\gmake.exe' -f makefile all 2>&1 | Tee-Object -FilePath build_log.txt

$daq = "$repo\SP2026-ME2\Fall 2026\Digital Twin TI Board Setup\cc3220_daq"
$env:TI_APPDATA_DIR = "$daq\build\uniflash_appdata"
$dslite = 'C:\ti\uniflash_9.6.0\deskdb\content\TICloudAgent\win\ccs_base\DebugServer\bin\DSLite.exe'
$cfg = "$daq\build\cc3220sf_xds110_uniflash.ccxml"
$out = "$PWD\build\dt_wifi_node.out"
& $dslite flash --config $cfg --core 0 --verbose --run $out
```

**Optional: the board's console** at **115200** baud, started before flashing in a fourth window:

```powershell
New-Item -ItemType Directory -Force runs | Out-Null
$p = New-Object System.IO.Ports.SerialPort 'COM3',115200,'None',8,'One'
$p.Open()
try { while ($true) { $l = $p.ReadLine(); $l; Add-Content 'runs\wifi_console_2b_01.txt' $l } } finally { $p.Close() }
```

**Optional: the security self-test**, in another window while the broker runs. It does not need the board. With the board running, `--inject` also sends a tampered, a forged and a replayed batch, and the receiver window should show them rejected:

```powershell
py host\dt_security_check.py
py host\dt_security_check.py --inject
```

## What you should see

On the console:

```text
[DT] ==== Bridge DT Wi-Fi node 0.3.0 ====
[DT] device CC3220SF_NODE_01, MAC ..., boot_id 1a2b3c4d
[DT] network "batphone 2.0", broker 172.20.10.2:8883, topic bridge/CC3220SF_NODE_01/batch
[DT] security: TLS 1.2 + login + HMAC, MQTT user dt_node01, key id k20261027-....
[DT] TLS: CA certificate dt-ca.pem written to the network processor
[DT] Wi-Fi: connecting to "batphone 2.0"...
[DT] Wi-Fi: got an IP address
[DT] MQTT: connecting to 172.20.10.2:8883...
[DT] MQTT: connected, publishing on bridge/CC3220SF_NODE_01/batch
```

On later boots the CA line says `already up to date`. The key itself is never printed.

In the Mosquitto window, the board's connection line ends with its user name, `u'dt_node01'`.

In the receiver window, the first line shows the link. On the laptop itself it is usually TLS 1.3 (the board uses 1.2):

```text
connected to 127.0.0.1:8883 as dt_receiver, TLSv1.3 TLS_AES_256_GCM_SHA384, listening on bridge/CC3220SF_NODE_01/batch
seq     12   3610 B  ok  z=+0.813 g  L1=   319512  L2=   639401  T=[31.13, 31.06, 30.25]  late=0
```

Packets are about 90 bytes larger than in stage 1 (the key id and the signature).

## If something goes wrong

| Symptom | Check |
|---|---|
| Build stops: `secrets.h is missing` | Run `py host\dt_setup_security.py` once |
| `MQTT: connection refused` | Mosquitto running with the config for the same stage as the build (2a on 1883, 2b on 8883), and the firewall rule for that port |
| `the broker refused the login` | The Mosquitto window says why. If the password was refused, the firmware and `host\secrets` come from different runs of the setup script. Rebuild and reflash |
| `TLS: the broker's certificate is not from the project CA` (-468) | Same cause. Rebuild and reflash after the last setup script run |
| `TLS: certificate date check failed` (-461) | The board's clock is set to the build time. Rebuild |
| Other negative `connect failed` numbers during 2b | Send the console log and the Mosquitto window. Stage 2a working rules out Wi-Fi, login and keys |
| Receiver: `REJECTED bad_mac` with no attack running | The board's key and `keys.json` do not match. Rebuild and reflash |
| Receiver: `REJECTED stale` now and then | The link stalled for over 10 s. Compare with `late=` and the gaps. `--max-age-ms` changes the limit |
| Receiver: `REJECTED stale_boot` after `--force` or on a new laptop | Old state. Use a new `--out-dir` or delete `runs\receiver_state.json` |
| Console stops after `TLS: CA certificate ...` and nothing else prints | The board stuck while starting the sensors (seen once on Dec 7 after several reloads in a row). Unplug the board for about 10 s, plug it back in and flash again |

## Output files

**`<name>_samples.csv`:** one row per 10 ms sample, from accepted packets only.
- The first 12 columns match the serial stream CSV exactly: `Time_ms, X_g, Y_g, Z_g, Temp1_C, Temp2_C, Temp3_C, LoadCell1_Raw, LoadCell2_Raw, Motor, LoadCell1_New, LoadCell2_New`.
- Two columns follow: `Boot_ID, Seq`.
- An empty field means no valid reading.

**`<name>_packets.csv`:** one row per packet that could be read, accepted or not:
- arrival time on the laptop, sequence number, packets missing before this one, duplicate and new-boot flags
- `host_minus_board_ms` (laptop time minus board time)
- the board's own counters (failed accelerometer reads, late slots, discarded seconds, failed publishes, seconds offline)
- `kid` and `verdict`: `accepted`, `duplicate`, `bad_mac`, `unknown_kid`, `wrong_key`, `unsigned`, `malformed`, `wrong_topic`, `replay`, `stale_boot` or `stale`
- `motor_pwm` and `motor_hz`: the motor condition the packet reports, empty for a `dt-batch/1.1` packet

**`<name>_rejected.log`:** every rejected packet with the reason. Each line is stamped with the time the packet was processed, not its arrival time, so this file is the one output that cannot be reproduced by a replay.

**`<name>_raw.jsonl`:** one line per message as it arrived: `rx_ms`, `topic`, `verdict` and `b64`, the payload base64-encoded exactly as received. On by default. `--no-raw-log` turns it off.

The signature covers the payload bytes verbatim, so this is the only form a run can be re-checked or replayed from. Without it a capture cannot pass the round-trip check, and no replay or tamper dataset can be built from it later.

**`<name>_manifest.json`:** what the run was taken under, written at the start and again at the end: the firmware commit, the SHA-256 of `build\dt_wifi_node.out` and of every `src\` and `host\` file, the key id, broker, device, TLS mode, the laptop's clock state, the access point, start and stop times, any `--note` text, and the run totals.

It also stores the receiver state as it was when the run began. `missing_before` and `new_boot` are worked out from that state, the receiver rewrites it as packets arrive, and it is shared by every run in an `--out-dir`, so once a run is over the file no longer describes how the run started. The copy in the manifest is what lets a replay come out identical.

The commit hash alone does not pin the firmware: `build\` is in `.gitignore`, so the hash of the `.out` is what identifies the binary that actually ran.

**`runs\receiver_state.json`:** the boots the receiver has seen, kept so that a replay is refused even after the receiver restarts.

## Recording a capture

The Week 10 clean capture spec asks for datasets taken under known conditions. `dt_capture_check.py` decides whether a run qualifies.

**Start the receiver first, then start the board.** A capture must contain the board's whole boot, so the checker fails a run whose first packet comes from a boot that began earlier ("capture starts at the board's boot"). The firmware is loaded by the debugger and does not survive a reset or a power cycle, so "start the board" means running the flash command from "Every run", which loads the firmware and starts a fresh boot.

1. Unplug the board's USB cable and plug it back in. The debugger-loaded firmware is gone after that, so nothing is publishing when the receiver starts. If older firmware is still running, its last few packets arrive before the reflash. The checker sets them aside with a warning, but a clean start is better.
2. Window 1: start Mosquitto with `host\secrets\mosquitto_2b.conf`.
3. Window 2: start the receiver with a new name and a note:
   ```powershell
   py host\dt_receiver.py --name cap_A_20261030 --note "bench clear, nobody touching it"
   ```
4. Window 3: run the flash command. The receiver shows `NEW BOOT` on the first packet. That is the start of the capture, not a reboot inside it, and the checker does not count it as one.
5. Leave everything alone for the capture's length, then press Ctrl+C in window 2.
6. Check the run:
   ```powershell
   py host\dt_capture_check.py runs\cap_A_20261030 --capture A
   ```

To record an event while a capture is running (the reboot in D, a bump, the phone being moved), run this in another window at the moment it happens. It adds a time-stamped note to the manifest and changes nothing else:

```powershell
py host\dt_capture_manifest.py --name cap_D_20261030 --phase note --note "board reflashed for the D reboot"
```

Do not use `--phase end` for this. It is written by the receiver when it stops, and running it by hand replaces the stop time and the run totals.

| Capture | Length | Rule |
|---|---|---|
| A, baseline | at least 5 min (300 packets) | receiver first, then the board. One boot, no receiver restart, no attacks |
| B, long run | at least 40 min (2,400 packets) | as A. CpE-2 needs about 40 min of clean data |
| C, second day | repeat of A on another day | as A, to measure day-to-day network jitter |
| D, reboot | about 10 min | as A, then at about minute 5 run the flash command again and add a note at that moment |

The spec's own packet counts assumed the Spring cadence of about 205 ms. This node sends one packet per second, so the thresholds above are re-derived from the durations the spec asked for.

**The reboot in D.** Until the firmware is in the board's serial flash, unplugging the USB cable leaves the board with nothing to run, so the D reboot is a reload with the flash command. It still gives a new `boot_id` and `seq` back near 0, which is what the checker tests. Once the firmware is in serial flash, a real power cycle (unplug and replug) is the better test of a genuine reboot.

Two of the checks are worth knowing about:

- **Board counters are totals since boot, not per packet.** `dropped` staying at 5 for the rest of a run is one event, not hundreds. The checker looks at where a counter steps up and whether a note explains it.
- **`not_connected` at the first packet.** The board discards each second until its first connection after boot, so on a correctly started capture the first packet's `seq` equals `not_connected` (typically 2 or 3). That is the normal start and passes. It is only a warning, and the start check fails, when the run began later in the boot.

A `duplicate` is the latest packet arriving twice, which MQTT may do after a lost acknowledgement. It is logged but not written twice, and it is not counted as an attack.

## Driving the motor

The default build keeps the motor off and P18 low, so it is safe to flash with the module connected or not. A motor build runs one condition from boot until the board is reloaded, as in ME-2's runs. The condition is set at build time, so changing it means rebuilding and reflashing.

**The QYF-740 module used on Oct 30 is safe to drive from P18.** Its marking has no datasheet, but its traces show IN going straight to the gate of an SI2302 N-channel MOSFET (fully on at 3.3 V), with a 4.7 kΩ pull-down, a flyback diode across the motor and no pull-up on IN. P18 sources about 0.7 mA into it. Check any other module the same way before connecting IN, because a module that pulls IN up to 5 V must not be connected to P18.

| Module pin | Connect to |
|---|---|
| VCC | 5 V, from a separate supply or the LaunchPad's 5 V pin (header 21). Not 3V3. The Oct 30 runs used header 21 with the laptop USB as the only supply, with no resets |
| GND | LaunchPad GND, and the separate supply's ground if one is used |
| IN | header 19 (P18) |

**Build one condition:**

```powershell
& 'C:\ti\ccs2101\ccs\utils\bin\gmake.exe' -f makefile all EXTRA_DEFS="-DDT_MOTOR_PWM=128 -DDT_MOTOR_HZ=10"
```

| ME-2 condition | `DT_MOTOR_PWM` | `DT_MOTOR_HZ` |
|---|---|---|
| V01, amplitude series | 64 | 10 |
| V02, amplitude series | 128 | 10 |
| V03, amplitude series | 192 | 10 |
| F02 to F16, frequency sweep | 128 | 2, 4, 6, 8, 10, 12, 14 or 16 |
| Full drive (CpE-1 only, not an ME-2 condition) | 255 | 10 |

Both values at build time are range checked. Either one at 0 means off. To go back to motor off, build without `EXTRA_DEFS`. The console prints the condition at startup, for example `[DT] motor: PWM 128/255 at 10 Hz (P18)`.

**What the drive does:** P18 switches at 1 kHz with a high time of PWM/255 of each cycle, inside on/off pulses at the set frequency. This is the Arduino sketch's `analogWrite(strength)` and half-period toggle, with three differences to keep in mind when comparing with ME-2's data:

- **PWM rate.** It is 1 kHz here. The Arduino's own rate depends on the board and pin. An eccentric motor should follow the average, but this has not been measured.
- **Pulse frequency.** It is exact here. The sketch truncates to whole milliseconds and its loop adds delay, so its 16 Hz was 16.13 Hz at best. Half periods here can differ by 1 ms (31 and 32 ms at 16 Hz) while the mean stays exact. At 8 and 16 Hz this puts the on time at 49.6 % of each period instead of 50 %.
- **Signal level.** IN swings to 3.3 V here. The Arduino's level depends on the board, and the module's third check is what confirms 3.3 V is enough.

**What gets recorded:** each packet carries the condition in `motor_pwm` and `motor_hz`, and the on/off pulse state per sample in `motor`, all covered by the signature. The receiver writes the state to the `Motor` column as 0 or 1, adds the condition to `_packets.csv` and to the manifest totals, and `dt_capture_check.py` fails a run whose condition changes. `Motor` is the pulse state, not the PWM level at that instant, which matches ME-2's column.

**Hardware results (Oct 30).** One motor-off reference, one bench run off the bridge, two mounts each of PWM 64, 128 and 192, and one PWM 255 run, all at 10 Hz with the motor taped to the beam. RMS is after a straight-line detrend per axis, the same method as ME-2's report.

| Run | PWM | z RMS (g) | y RMS (g) | Link |
|---|---|---|---|---|
| `motor_ref_off` | off | 0.0039 | 0.0034 | clean |
| `motor_V01_F10_r1`, `_r2` | 64 | 0.0038, 0.0039 | 0.0033, 0.0033 | 1 packet dropped in r1 |
| `motor_V02_F10_r1`, `_r2` | 128 | 0.0037, 0.0038 | 0.0031, 0.0031 | 26 s MQTT gap in r2 |
| `motor_V03_F10_r1`, `_r2` | 192 | 0.0075, 0.0076 | 0.0099, 0.0102 | clean |
| `motor_V255_F10_r1` | 255 | 0.0165 | 0.0246 | 10 s stall, one packet rejected `stale` |

- **The drive works.** The `Motor` column alternates exactly 5 samples on and 5 off, samples stay 10 ms apart, `late_slots` stays at 0, and the bench run shows no electrical pickup on the load cells.
- **The response is a threshold.** PWM 64 and 128 cannot be told apart from motor off. PWM 192 is 2 to 3 times the floor and 255 is 5 to 7 times.
- **About one level weaker than ME-2.** Our PWM 255 is close to ME-2's Sept 18 PWM 192 (z 0.0145 g). The cause is not known. Candidates are the LaunchPad 5 V under load, ME-2's mounting, or ME-2's noise floor.
- **Mounting matters for the load cells.** Remounting changed load-cell noise at PWM 192 from 99/75 to 29/32 counts, while accelerometer RMS repeated within 3 %. The mounting method must be fixed and recorded for vibration runs.
- **The accelerometer mostly sees spin-up and spin-down.** At 100 Hz output the ADXL345 passes motion below 50 Hz, and the motor at full speed shakes near 150 Hz. ME-2 records at the same rate, so their data shares this.
- A fix made after these runs publishes the retained `online` message before the data publisher can use the link. Two blocking QoS 1 publishes from different tasks could lose a PUBACK, which caused `pub_fail` = 1 at the start of 2 of 5 boots. It is in firmware 0.3.0.

Still to do: a mounted run per V level at ME-2's position with a fixed, recorded mounting, and a check of the 5 V supply under load.

## Attack injection (demo only)

For the attack write-up the project models two different attackers. Each attack lives with the actor that could really do it.

| Attack | Actor | Where it runs | What catches it |
|---|---|---|---|
| offset, scale, freeze, replay, drift, suppress | Compromised node (holds the key) | This firmware, on the board | Nothing in the receiver. The packets are signed correctly, so they are accepted. Only the twin residual or the AI model can flag them |
| tamper, replay (resend old packets unchanged), drop, delay, burst | Network attacker (no key) | CpE-2's relay `FA2026-CpE2/demo_live/mitm_relay.py`, in its keyless modes | The receiver's signature, replay and freshness checks |

The split follows which attacks need the HMAC key. CpE-2's `FA2026-CpE2/demo_live/mitm_relay.py` is a key-holding MITM relay that demonstrates both classes. Its re-signing modes (offset, scale, freeze, freshreplay, fault) alter a reading and sign the result, so they only work with the key. Under this project's framing that is the **compromised-node** actor, which we model on the board rather than in a relay. Its keyless modes (tamper, replay, drop, delay, burst) change, resend, drop, hold back or bunch up packets that are already signed, which is the **network** actor. The relay's `replay` resends old authentic packets exactly as they were. That is different from the board's `replay`, which puts an old window of values into new, correctly signed batches.

A board with the key can sign any values, so its attacks cannot be caught by the signature. A network attacker without the key is limited to the keyless moves above, and the receiver rejects every one that changes or repeats a packet. Holding packets back is caught by the freshness check once the delay passes the limit (`--max-age-ms`, 10 s by default). A shorter delay or a dropped packet shows up only as a late arrival or a gap. (When `mitm_relay.py` is given the key it can also re-sign, but that is the same capability as the compromised node and is covered here by the board modes.)

**Board modes.** The attack changes the load-cell values before the batch is encoded and signed. `cell` is 0 or 1.

| Mode | Parameter | What it does |
|---|---|---|
| `off` | none | Byte-for-byte identity: the batch is not touched |
| `offset` | counts (int32) | Adds the counts to every sample of the cell |
| `drift` | counts (int32) | Adds the counts again every batch, so the offset grows |
| `scale` | multiplier, e.g. `1.1` | Multiplies every sample of the cell |
| `freeze` | none | Holds the cell at the last value of the last healthy batch |
| `replay` | none | Repeats the last healthy batch's values for the cell |
| `suppress` | threshold in counts | Flattens a batch to its first value if it moves by the threshold or more, or the motor is on. Quiet batches pass through |

`freeze` and `replay` need a healthy batch to copy. If none has been captured yet (no `off` batch has gone out, and this is the first `freeze`/`replay` batch), that first batch is captured and passed through unaltered, with the truth line `not_armed`; the **next** batch is attacked. So a build-time `freeze` or `replay` default arms after one batch, and a live `freeze`/`replay` command with no prior healthy window arms on its second batch.

**Pick a default at build time.** One mode per build, as in "Driving the motor":

```powershell
& 'C:\ti\ccs2101\ccs\utils\bin\gmake.exe' -f makefile all EXTRA_DEFS="-DDT_ATTACK_MODE=ATK_OFFSET -DDT_ATTACK_CELL=0 -DDT_ATTACK_OFFSET_COUNTS=50000"
```

The other macros are `DT_ATTACK_SCALE` and `DT_ATTACK_EVENT_THRESHOLD`. Without `DT_ATTACK_MODE` the build is `ATK_OFF`.

**Switch live.** This is off unless the firmware is built with `EXTRA_DEFS="-DDT_ATTACK_CONTROL=1"`. A default build never subscribes to `attack_cmd`, so a stale retained command cannot reach an honest run; only the build-time default (`DT_ATTACK_MODE`) applies there. With the control channel built in, the board subscribes to `bridge/CC3220SF_NODE_01/attack_cmd`. Two users can write that topic: the demo operator `dt_operator` (whose password is in `host\secrets\keys.json` under `mqtt_users`) and the board itself, because its publish rule is `write bridge/CC3220SF_NODE_01/#`. The receiver cannot. Commands are ASCII, comma separated, no spaces:

```text
off
offset,<cell>,<int>     drift,<cell>,<int>     scale,<cell>,<decimal>
suppress,<cell>,<int>   freeze,<cell>          replay,<cell>
```

```powershell
mosquitto_pub -h 127.0.0.1 -p 8883 --cafile host\secrets\ca.crt -u dt_operator -P <password> -t bridge/CC3220SF_NODE_01/attack_cmd -r -m "offset,0,50000"
```

Add `-r` as shown so the command is retained. With `DT_ATTACK_CONTROL=1` the board applies the retained command on every reconnect and after a reboot, so a retained command overrides the build-time default for as long as it stays on the broker. Re-delivery of a command identical to the mode already running is a no-op: the board ignores it (the console says `unchanged, ignored`), so a reconnect does not restart `drift`. To restart `drift`, send `off` first, then the drift command again.

Publish a retained `off` to clear the attack. That **replaces** the retained message with `off`; it does not delete it, so the next reconnect still sees `off` and stays honest. (To delete the retained message entirely, publish an empty retained payload: `-r -n`. The parser rejects an empty payload harmlessly, so a stray empty command is ignored.) A malformed command is ignored and the console says so. For stage 2a use port 1883 and drop `--cafile`.

**Reconnects.** The board subscribes to `attack_cmd` once, at startup, and the SDK subscribes again after each reconnect. This was checked on the board on Dec 7: Mosquitto was stopped for about 20 s, the board failed to connect three times (`connect failed: -111`), and commands still worked after it reconnected. The attack that was running carried on without restarting, but the batches made while disconnected were not sent. A refused login has not been tested. With `DT_ATTACK_CONTROL=1` the console prints `WARN: login refused or MQTT library error. If live attack commands stop working after it reconnects, reset the board` in that case only. If you see it and commands stop working, reset (reflash) the board.

**Ground truth.** For every attacked batch the board prints a console line and publishes the same text, not retained, to `bridge/CC3220SF_NODE_01/truth`:

```text
[DT] ATK mode=offset seq=41 cell=0 param=50000 boot=1a2b3c4d
```

The label ends with ` boot=<8 hex>`, the same `boot_id` the signed batch carries, so a label joins to a batch by `(boot_id, seq)`. `param` is the value applied (the scale prints as `1.100`, for `freeze` the frozen value, for `replay` the window length). A `not_armed` line means the batch went out unaltered, so label it clean. Batches with no attack print nothing.

To record the labels next to a receiver run, subscribe as `dt_operator` and append each line to a file, for example:

```powershell
$pw = (Get-Content host\secrets\keys.json -Raw | ConvertFrom-Json).mqtt_users.dt_operator.password
& 'C:\Program Files\mosquitto\mosquitto_sub.exe' -h 127.0.0.1 -p 8883 --cafile host\secrets\ca.crt -u dt_operator -P $pw -t bridge/CC3220SF_NODE_01/truth | ForEach-Object { $_; Add-Content 'runs_dec07\truth_<name>.txt' $_ }
```

`Tee-Object` also works, but in Windows PowerShell 5 it writes UTF-16, so open such a file with `encoding="utf-16"` in Python.

A label consumer must ignore any line on this topic that does not start with `ATK ` (with the trailing space). The security self-test publishes `board selftest` here, so that one is not a label. The receiver and any detector must never read this topic at all. The ACL gives it to `dt_operator` only, and the receiver can read just `batch` and `status`.

**Upgrading existing secrets.** Secrets made before this change have no `dt_operator` user and the old ACL. Run `py host\dt_setup_security.py --force` (see "Changing the keys"), then rebuild and reflash the board and restart Mosquitto.

## Packet format (`dt-batch/1.2`)

Version 1.2 adds `motor_pwm`, `motor_hz` and `motor` to 1.1. The receiver still accepts 1.1 from a board running an older build, and writes `Motor` as 0 for it. CpE-2's committed `dtbatch.py` accepts 1.2.

Topic `bridge/CC3220SF_NODE_01/batch`, QoS 1, about 3.7 KB per packet:

```json
{"schema":"dt-batch/1.2","kid":"k20261027-3fa1","device_id":"CC3220SF_NODE_01","boot_id":"1a2b3c4d",
 "seq":41,"fs_hz":100,"t0_ms":123450,"n":100,"accel_lsb_g":0.00390625,"motor_pwm":128,"motor_hz":10,
 "dt_ms":[0,10,20,...],"ax":[-130,...],"ay":[58,...],"az":[208,...],
 "l1":[319500,...],"l2":[null,...,639400,...],"l1_new":"1000000010...","l2_new":"...",
 "motor":"0000011111...","temp_c":[30.5,null,29.69],
 "diag":{"uptime_ms":124450,"accel_fail":1,"late_slots":0,"dropped":0,"pub_fail":0,"not_connected":0},
 "mac":"5f0c...64 hex characters..."}
```

**How the signature works:**
1. The board builds the payload without `mac`.
2. It computes HMAC-SHA256 over every byte before the closing brace.
3. It replaces the closing brace with `,"mac":"<64 hex>"}`.

The receiver verifies the bytes before the last `,"mac":"` exactly as they arrived, so no JSON re-encoding can change what was signed.

- **`kid`** names the key, so keys can be replaced later without guessing.
- **`boot_id`** is a fresh random number from the radio chip at every power-up. With `seq` it tells a reboot (new `boot_id`, `seq` back at 0) from a replay (old `boot_id` or old `seq`).
- **Raw counts:** accelerometer and load values are raw counts, as in stage 1.
- **`bridge/CC3220SF_NODE_01/status`** stays retained: `online` after each connect, and `offline` as the MQTT will.

## Changing the keys

```powershell
py host\dt_setup_security.py --force
```

This replaces every key, password and certificate. Then rebuild and reflash the board, restart Mosquitto, and start the receiver with a new `--out-dir` (or delete `runs\receiver_state.json`). Keep a copy of the old `keys.json` if old runs need to be verified again.

## Not in stage 2

- **Keys in secure storage** on the board, and a per-session nonce (see "What it does not stop").
- **Persistent firmware.** The `.out` loaded through the debugger is gone after a power cycle. The Nov 5 demo still ran this way. Flashing it into the board's serial flash is still open.

## Tests

`tests/run_tests.sh` runs the HMAC vectors, the motor timing arithmetic, the payload encoder and signer, the attack module (`test_attack.c`), the attack command parser (`test_attack_cmd.c`), the attack set/apply race (`test_attack_race.c`), the receiver unit tests (including a check that a board-side forged packet is accepted) and the capture replay tests. `--e2e` adds the setup script, then a fake board, Mosquitto, the receiver and the security self-test for stage 2a and stage 2b. It runs on any machine with gcc, openssl, Python 3 with paho-mqtt and cryptography and, for `--e2e`, Mosquitto.

`tests/test_capture_replay.py` builds and signs its own packets, so it is the one stage that needs no compiler and can be run on its own:

```powershell
py tests\test_capture_replay.py
```

It records four runs, replays each from its raw log and requires the samples and packets CSVs to come back byte for byte: a clean run, a run with a sequence gap, a run containing refused packets, and a run that starts mid-stream from an existing receiver state. The last case also checks the opposite: replaying without the starting state does *not* reproduce the run, which is what makes the manifest's copy of it necessary. A fifth case tests the capture start rules: a capture that opens on a fresh boot passes A, one that begins mid-boot fails only the start check, a later reboot still fails A, and D with the opening boot plus one reboot passes. A sixth case covers the motor fields: the pulse state reaches the samples, a change of condition inside a run fails the check, and `dt-batch/1.1` packets are still accepted with `Motor` at 0.
