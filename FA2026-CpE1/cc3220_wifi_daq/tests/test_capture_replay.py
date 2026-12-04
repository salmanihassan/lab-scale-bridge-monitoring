#!/usr/bin/env python3
"""
Tests that a run can be replayed from its raw log and come out identical.

  python test_capture_replay.py

This is what makes <name>_raw.jsonl worth keeping: the signature covers the
payload bytes exactly as they arrived, so a capture is only re-checkable if
those bytes were stored verbatim. A replay that reproduces the CSVs byte for
byte proves the stored bytes are complete and that nothing in the pipeline
depends on when it ran.

Three things have to be fed back in to get an identical result:

  * the arrival time of each packet, from the raw log, because the packets CSV
    records it and the freshness check compares against it
  * the receiver state as it was when the run began, from the manifest, because
    missing_before and new_boot are derived from it and the receiver rewrites
    it as packets arrive
  * --max-age-ms, also from the manifest, because it decides "stale"

<name>_rejected.log is deliberately not compared. Its lines are stamped with
the wall-clock time the packet was processed rather than with the arrival time,
so it cannot reproduce and is not evidence of anything.

The packets are built and signed here in Python rather than by the C encoder,
so this runs without a compiler. test_receiver.py covers the C signer.
"""
import base64
import csv
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HOST = os.path.join(HERE, "..", "host")
sys.path.insert(0, HOST)
import dt_receiver as R          # noqa: E402
import dt_capture_check as C     # noqa: E402

TEST_KEY = bytes(range(32))
OTHER_KEY = b"\x02" * 32
DEVICE = "CC3220SF_NODE_01"
KEYS = {"ktest": (DEVICE, TEST_KEY)}
TOPIC = f"bridge/{DEVICE}/batch"
BOOT = "1a2b3c4d"
N = 4                            # samples per packet, small to keep the test quick
fails = 0


def check(cond, what):
    global fails
    print(("PASS " if cond else "FAIL ") + what)
    fails += 0 if cond else 1


def batch(seq, boot=BOOT, n=N, key=TEST_KEY, kid="ktest", t0=None, device=DEVICE,
          motor=(128, 10), schema="dt-batch/1.2"):
    """One signed packet, laid out the way the board lays it out."""
    t0 = seq * 1000 if t0 is None else t0
    d = {"schema": schema, "kid": kid, "device_id": device, "boot_id": boot,
         "seq": seq, "fs_hz": 100, "t0_ms": t0, "n": n, "accel_lsb_g": 0.00390625,
         "dt_ms": [i * 10 for i in range(n)],
         "ax": [-130 + i for i in range(n)], "ay": [58] * n, "az": [208] * n,
         "l1": [319500 + seq] * n,
         "l2": [None] + [639400 + seq] * (n - 1),
         "l1_new": "1" + "0" * (n - 1), "l2_new": "0" * n,
         "temp_c": [30.5, None, 29.69],
         "diag": {"uptime_ms": t0 + 1000, "accel_fail": 0, "late_slots": 0,
                  "dropped": 0, "pub_fail": 0, "not_connected": 0}}
    if schema == "dt-batch/1.2":
        d.update(motor_pwm=motor[0], motor_hz=motor[1], motor="01" * (n // 2) + "0" * (n % 2))
    body = json.dumps(d, separators=(",", ":")).encode()[:-1]
    return R.sign(body, key)


def make_run(out_dir, name, messages, start_state=None, max_age_ms=10000):
    """Record a run, then write the manifest a replay needs. Returns the base path."""
    os.makedirs(out_dir, exist_ok=True)
    state_path = os.path.join(out_dir, "receiver_state.json")
    if start_state is not None:
        with open(state_path, "w") as f:
            json.dump(start_state, f)
    rx = R.Receiver(out_dir, name, KEYS, quiet=True, state_path=state_path,
                    max_age_ms=max_age_ms)
    for raw, topic, rx_ms in messages:
        rx.on_batch(raw, topic, rx_ms)
    rx.close()
    base = os.path.join(out_dir, name)
    # Only the two fields a replay reads. dt_capture_manifest writes the full
    # record. This keeps the test off git, w32tm and netsh.
    with open(base + "_manifest.json", "w") as f:
        json.dump({"manifest_version": 1, "name": name,
                   "link": {"max_age_ms": max_age_ms},
                   "receiver_state_at_start": rx.start_state}, f)
    return base, rx


def replay_matches(base, label):
    """Replay the raw log and compare the two CSVs byte for byte."""
    raw = C.read_raw(base)
    check(raw is not None, f"{label}: a raw log was written")
    if raw is None:
        return
    got = C.replay(base, raw, KEYS)
    check(got is not None, f"{label}: the manifest gave a starting state to replay from")
    if got is None:
        return
    for suffix in ("_samples.csv", "_packets.csv"):
        want = open(base + suffix, "rb").read()
        same = got[suffix] == want
        check(same, f"{label}: replay reproduces {suffix} byte for byte"
                    + ("" if same else f" ({len(got[suffix])} vs {len(want)} bytes)"))


def macs_verify(base, label, expect_genuine):
    """Every packet the run accepted must still verify from the stored bytes alone."""
    import hashlib
    import hmac
    verified = bad = 0
    for rec in C.read_raw(base) or []:
        payload = base64.b64decode(rec["b64"])
        parts = R.split_signed(payload)
        if parts is None:
            continue
        signed, mac = parts
        if hmac.compare_digest(
                hmac.new(TEST_KEY, signed, hashlib.sha256).hexdigest().encode(), mac):
            verified += 1
        else:
            bad += 1
    check(verified == expect_genuine,
          f"{label}: {verified} of {expect_genuine} genuine signatures verify from the raw log")
    return bad


def case_clean(tmp):
    msgs = [(batch(s), TOPIC, 1700000000000 + s * 1000) for s in range(5)]
    base, rx = make_run(os.path.join(tmp, "clean"), "cap_clean", msgs)
    check(rx.verdicts[R.ACCEPTED] == 5, f"clean: 5 accepted ({dict(rx.verdicts)})")
    check(len(C.read_raw(base)) == 5, "clean: one raw line per packet")
    replay_matches(base, "clean")
    macs_verify(base, "clean", 5)


def case_gap(tmp):
    seqs = [0, 1, 5, 6]
    msgs = [(batch(s), TOPIC, 1700000000000 + s * 1000) for s in seqs]
    base, rx = make_run(os.path.join(tmp, "gap"), "cap_gap", msgs)
    check(rx.n_missing == 3, f"gap: 3 packets counted missing ({rx.n_missing})")
    with open(base + "_packets.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    check(rows[2]["missing_before"] == "3", f"gap: missing_before recorded ({rows[2]['missing_before']})")
    replay_matches(base, "gap")
    macs_verify(base, "gap", 4)


def case_rejects(tmp):
    """The raw log has to carry the packets that were refused, not just the good ones."""
    good = batch(0)
    tampered = good.replace(b'"ay":[58', b'"ay":[59', 1)
    msgs = [
        (good, TOPIC, 1700000000000),
        (batch(1), TOPIC, 1700000001000),
        (tampered, TOPIC, 1700000002000),                       # bad_mac
        (batch(0), TOPIC, 1700000003000),                       # replay
        (batch(2, kid="knope"), TOPIC, 1700000004000),          # unknown_kid
        (b"{not json", TOPIC, 1700000005000),                   # malformed
        (batch(3), "bridge/OTHER/batch", 1700000006000),        # wrong_topic
        (batch(4), TOPIC, 1700000007000),
    ]
    base, rx = make_run(os.path.join(tmp, "rejects"), "cap_rejects", msgs)
    raw = C.read_raw(base)
    verdicts = [r["verdict"] for r in raw]
    check(len(raw) == len(msgs), f"rejects: every message is in the raw log ({len(raw)})")
    for want in ("bad_mac", "replay", "unknown_kid", "malformed", "wrong_topic"):
        check(want in verdicts, f"rejects: raw log records the {want} verdict")
    check(verdicts.count(R.ACCEPTED) == 3, f"rejects: 3 accepted ({verdicts})")
    replay_matches(base, "rejects")


def case_warm_state(tmp):
    """A run that starts mid-stream, as the real 30-minute run did.

    Its receiver had already seen seq 10 of this boot, so the first packet of
    the run reports 51 missing before it. Without the manifest's copy of that
    state a replay would start from nothing and record 0 instead.
    """
    state = {DEVICE: {"boot": BOOT, "last_seq": 10, "old_boots": []}}
    seqs = [62, 63, 64]
    msgs = [(batch(s), TOPIC, 1700000000000 + s * 1000) for s in seqs]
    base, rx = make_run(os.path.join(tmp, "warm"), "cap_warm", msgs, start_state=state)
    with open(base + "_packets.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    check(rows[0]["missing_before"] == "51",
          f"warm: first packet reports 51 missing before it ({rows[0]['missing_before']})")
    replay_matches(base, "warm")

    # The point of the snapshot: replaying without it gets a different answer.
    raw = C.read_raw(base)
    with open(base + "_manifest.json") as f:
        man = json.load(f)
    man["receiver_state_at_start"] = {}
    blind = os.path.join(tmp, "warm", "blind")
    os.makedirs(blind, exist_ok=True)
    shutil.copy(base + "_raw.jsonl", os.path.join(blind, "cap_warm_raw.jsonl"))
    with open(os.path.join(blind, "cap_warm_manifest.json"), "w") as f:
        json.dump(man, f)
    got = C.replay(os.path.join(blind, "cap_warm"), raw, KEYS)
    want = open(base + "_packets.csv", "rb").read()
    check(got["_packets.csv"] != want,
          "warm: replaying without the starting state does NOT reproduce the run")


def case_capture_start(tmp):
    """Step 2 rule: start the receiver, then reset the board.

    The first packet of such a capture is flagged new_boot (the state file still
    holds the previous boot) and its seq equals the seconds the board discarded
    before connecting. That must pass for A and count no reboot. A run that
    starts mid-boot, like the Oct 29 30-minute run, must fail the start check.
    """
    def row(seq, boot="b1", new_boot=0, not_connected=2, pub_fail=0):
        return {"seq": str(seq), "boot_id": boot, "new_boot": str(new_boot),
                "not_connected": str(not_connected), "dropped": "0", "pub_fail": str(pub_fail),
                "host_rx_iso": f"t{seq}"}

    def run_checks(accepted, profile):
        rep = C.Report()
        C.check_single_boot(rep, accepted, C.PROFILES[profile])
        C.check_starts_at_boot(rep, accepted)
        return [r[1] for r in rep.failed]

    fresh = [row(2, new_boot=1)] + [row(s) for s in range(3, 8)]
    check(run_checks(fresh, "A") == [], "start: fresh boot with new_boot on the first packet passes A")
    late = [row(118)] + [row(s) for s in range(119, 124)]
    check(run_checks(late, "A") == ["capture starts at the board's boot"],
          "start: a run that begins mid-boot fails only the start check")
    mid = fresh + [row(2, boot="b2", new_boot=1)] + [row(s, boot="b2") for s in range(3, 6)]
    check(sorted(run_checks(mid, "A")) == ["no reboot inside the run", "one boot only"],
          "start: a reboot after the first packet still fails A")
    check(run_checks(mid, "D") == [], "start: D with the capture-start boot plus one reboot passes")

    # Oct 30 bench runs: a failed send at startup, and the old firmware's tail.
    failed_send = [row(6, new_boot=1, not_connected=5, pub_fail=1)] + [row(s, not_connected=5, pub_fail=1)
                                                                       for s in range(7, 12)]
    check(run_checks(failed_send, "A") == [], "start: a send that failed at startup still counts as a fresh start")
    tail = [row(s, boot="b0", not_connected=5) for s in range(254, 261)]
    run = tail + [row(1, boot="b1", new_boot=1, not_connected=1)] + [row(s, boot="b1", not_connected=1)
                                                                     for s in range(2, 8)]
    kept, cut = C.split_previous_boot(run)
    check(len(cut) == 7 and kept[0]["boot_id"] == "b1" and run_checks(kept, "A") == [],
          "start: the old firmware's leading packets are set aside and the new boot passes A")
    late = [row(s) for s in range(118, 125)]
    kept, cut = C.split_previous_boot(late)
    check(cut == [] and run_checks(kept, "A") == ["capture starts at the board's boot"],
          "start: a single boot that began early is still failed, not set aside")
    steps = C.counter_steps(run, "not_connected")
    check(steps == [], f"counters: the reset at a new boot is not a step ({steps})")


def case_motor(tmp):
    """The pulse state reaches the samples, and a run holds one motor condition."""
    def statuses(base):
        rep = C.Report()
        with open(base + "_packets.csv", newline="") as f:
            C.check_motor(rep, list(csv.DictReader(f)))
        return rep

    msgs = [(batch(s), TOPIC, 1700000000000 + s * 1000) for s in range(3)]
    base, rx = make_run(os.path.join(tmp, "motor"), "cap_motor", msgs)
    with open(base + "_samples.csv", newline="") as f:
        motor = [r["Motor"] for r in csv.DictReader(f)]
    check(motor[:4] == ["0", "1", "0", "1"], f"motor: pulse state in the samples ({motor[:4]})")
    check(rx.motor_conditions == [{"pwm": 128, "hz": 10}], f"motor: condition kept ({rx.motor_conditions})")
    check(not statuses(base).failed, "motor: one condition passes the check")
    replay_matches(base, "motor")

    msgs = [(batch(s, motor=(0, 0)), TOPIC, 1700000000000 + s * 1000) for s in range(3)]
    base, _ = make_run(os.path.join(tmp, "motor_off"), "cap_off", msgs)
    rep = statuses(base)
    check(not rep.failed and rep.rows[0][2] == "motor off", f"motor: an off build reads as off ({rep.rows[0][2]})")

    msgs = [(batch(0), TOPIC, 1700000000000),
            (batch(1, motor=(192, 10)), TOPIC, 1700000001000)]
    base, _ = make_run(os.path.join(tmp, "motor_two"), "cap_two", msgs)
    check(len(statuses(base).failed) == 1, "motor: a change of condition inside a run fails the check")

    # A board still running the old build must keep working, with Motor at 0.
    msgs = [(batch(s, schema="dt-batch/1.1"), TOPIC, 1700000000000 + s * 1000) for s in range(3)]
    base, rx = make_run(os.path.join(tmp, "motor_old"), "cap_old", msgs)
    check(rx.verdicts[R.ACCEPTED] == 3, f"motor: dt-batch/1.1 still accepted ({dict(rx.verdicts)})")
    with open(base + "_samples.csv", newline="") as f:
        check({r["Motor"] for r in csv.DictReader(f)} == {"0"}, "motor: dt-batch/1.1 writes Motor as 0")
    rep = statuses(base)
    check(not rep.failed and rep.rows[0][0] == C.SKIP, "motor: dt-batch/1.1 skips the condition check")
    replay_matches(base, "motor 1.1")


def main():
    tmp = tempfile.mkdtemp(prefix="dt_capture_replay_")
    try:
        case_clean(tmp)
        case_gap(tmp)
        case_rejects(tmp)
        case_warm_state(tmp)
        case_capture_start(tmp)
        case_motor(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("ALL PASS" if not fails else f"{fails} FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
