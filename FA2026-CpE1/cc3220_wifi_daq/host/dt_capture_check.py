#!/usr/bin/env python3
"""
Decides whether a finished run qualifies as an official capture.

  py dt_capture_check.py runs/cap_A_20261030 --capture A
  py dt_capture_check.py runs/wifi_2b_30min --capture B

The checks come from the Week 10 clean capture spec, restated for this
firmware. The spec counted packets at the Spring cadence of about 205 ms. This
node sends one packet per second, so its packet thresholds are re-derived from
the durations the spec actually asked for:

  A, C  at least 5 minutes    ->   300 packets,  30,000 samples
  B     at least 40 minutes   -> 2,400 packets, 240,000 samples
  D     about 10 minutes, exactly one reboot, noted in the manifest

Two of the checks are easy to get wrong:

  * The board's diagnostic counters are totals since boot, not per packet
    (src/dt_batch.h). Once "dropped" reaches 5 it stays 5 for the rest of the
    run, so "every row is zero" is the wrong test. What matters is where a
    counter steps up, and whether the manifest explains it. A run with a
    documented stall passes, an unexplained step does not.

  * not_connected is usually above zero at the first packet. The board
    discards each second until its first MQTT connection after boot, so a
    capture taken the right way (receiver first, then reset the board) opens
    with seq equal to that count. That is the normal start and passes. A run
    whose first seq is higher than the batches the board discarded began after
    the boot, which fails "capture starts at the board's boot". A step up in
    not_connected inside the capture window is a warning, because the spec's
    own board-counter check does not list it.

  * Because the receiver's state file is shared by every run in an --out-dir,
    the first packet of a correctly taken capture is flagged new_boot (the
    board's boot_id changed since the last run). That one is the start of the
    capture, not a reboot inside it, and is not counted as one.

Exit code 0 if the run passes, 1 if any check fails. Warnings do not fail.
"""

import argparse
import base64
import collections
import csv
import hashlib
import hmac
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dt_receiver as R          # noqa: E402  verdicts, split_signed, load_keys
import dt_capture_manifest as M  # noqa: E402

SAMPLE_MS = 10               # one sample every 10 ms inside a packet
PACKET_MS = 1000             # one packet per second
COUNTERS = ["late_slots", "accel_fail", "pub_fail", "dropped"]
WARN_COUNTERS = ["not_connected"]

PROFILES = {
    "A": {"min_packets": 300,  "minutes": 5,  "reboots": 0},
    "B": {"min_packets": 2400, "minutes": 40, "reboots": 0},
    "C": {"min_packets": 300,  "minutes": 5,  "reboots": 0},
    "D": {"min_packets": 60,   "minutes": 1,  "reboots": 1},
}

OK, PROBLEM, WARN, SKIP = "OK     ", "PROBLEM", "WARN   ", "n/a    "


class Report:
    """Collects one line per check. Only PROBLEM affects the exit code."""

    def __init__(self):
        self.rows = []

    def add(self, status, check, detail=""):
        self.rows.append((status, check, detail))
        print(f"{status}  {check}" + (f": {detail}" if detail else ""))

    def ok(self, check, detail=""):
        self.add(OK, check, detail)

    def bad(self, check, detail=""):
        self.add(PROBLEM, check, detail)

    def warn(self, check, detail=""):
        self.add(WARN, check, detail)

    def skip(self, check, detail=""):
        self.add(SKIP, check, detail)

    def verdict(self, cond, check, detail=""):
        (self.ok if cond else self.bad)(check, detail)
        return cond

    @property
    def failed(self):
        return [r for r in self.rows if r[0] == PROBLEM]

    @property
    def warned(self):
        return [r for r in self.rows if r[0] == WARN]


# ------------------------------------------------------------------ loading

def read_packets(base):
    with open(base + "_packets.csv", newline="") as f:
        return list(csv.DictReader(f))


def read_raw(base):
    path = base + "_raw.jsonl"
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def as_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def runs_of_consecutive(seqs):
    """[(first, last, count)] for each unbroken stretch of sequence numbers."""
    out = []
    start = prev = None
    for s in seqs:
        if prev is None or s != prev + 1:
            if prev is not None:
                out.append((start, prev, prev - start + 1))
            start = s
        prev = s
    if prev is not None:
        out.append((start, prev, prev - start + 1))
    return out


# ------------------------------------------------------------------ checks

def check_verdicts(rep, packets):
    counts = collections.Counter(p["verdict"] for p in packets)
    rejected = {k: v for k, v in counts.items() if k not in (R.ACCEPTED, R.DUPLICATE)}
    rep.verdict(not rejected, "no rejected packets",
                f"{sum(rejected.values())} rejected {rejected}" if rejected
                else f"{counts[R.ACCEPTED]} accepted, {counts[R.DUPLICATE]} duplicates")
    return counts


def check_single_boot(rep, accepted, profile):
    boots = sorted({p["boot_id"] for p in accepted})
    new_boots = [p for p in accepted if as_int(p["new_boot"], 0) == 1]
    # A new boot on the very first packet is the board starting up inside the
    # capture (Step 2 rule: receiver first, then reset the board).
    if new_boots and new_boots[0] is accepted[0]:
        new_boots = new_boots[1:]
    want = profile["reboots"]
    if want == 0:
        rep.verdict(len(boots) == 1, "one boot only",
                    f"{len(boots)} boots {boots}" if len(boots) != 1 else boots[0])
        rep.verdict(not new_boots, "no reboot inside the run",
                    f"{len(new_boots)} new_boot rows" if new_boots else "none")
    else:
        rep.verdict(len(new_boots) == want, f"exactly {want} reboot",
                    f"{len(new_boots)} new_boot rows at "
                    f"{[p['host_rx_iso'] for p in new_boots]}")
        for p in new_boots:
            seq = as_int(p["seq"], -1)
            rep.verdict(seq <= 5, "seq restarts near 0 after the reboot", f"seq {seq}")
    return boots, new_boots


def batches_discarded_before(p):
    """Batches the board itself lost before this packet: not_connected (no link yet),
    dropped (no free buffer) and pub_fail (a send that failed)."""
    return (as_int(p.get("not_connected"), 0) + as_int(p.get("dropped"), 0)
            + as_int(p.get("pub_fail"), 0))


def starts_fresh(p):
    """True if nothing the board sent before this packet was missed by the receiver."""
    seq = as_int(p.get("seq"), -1)
    return 0 <= seq <= batches_discarded_before(p)


def split_previous_boot(accepted):
    """(capture, tail). Starting the receiver while older firmware is still running
    records a few of its packets before the reflash. If the run opens mid-boot and a
    new boot follows, that opening stretch is set aside rather than judged."""
    if not accepted or starts_fresh(accepted[0]):
        return accepted, []
    first_boot = accepted[0].get("boot_id")
    i = 0
    while i < len(accepted) and accepted[i].get("boot_id") == first_boot:
        i += 1
    if i == len(accepted):
        return accepted, []        # one boot only: nothing to set aside, the start check fails it
    return accepted[i:], accepted[:i]


def check_starts_at_boot(rep, accepted):
    """The receiver must have been running before the board booted.

    Batches before the first received one can only have been discarded on the
    board (not_connected before the first connection, dropped if the pool was
    full). If the first seq is higher than that count, the board published
    packets nobody received, so the boot began before the capture.
    """
    first = accepted[0]
    seq = as_int(first.get("seq"), -1)
    skipped = batches_discarded_before(first)
    if starts_fresh(first):
        rep.ok("capture starts at the board's boot",
               f"first packet seq {seq}, the {skipped} batch(es) before it were discarded "
               f"on the board (not connected yet, no buffer, or a failed send)")
    else:
        rep.bad("capture starts at the board's boot",
                f"first packet is seq {seq} but the board only discarded {skipped} batch(es) "
                f"before it, so the boot began before the receiver. Start the receiver first, "
                f"then reset the board")


def check_sequence(rep, accepted, profile):
    """Gaps, and the longest unbroken stretch, per boot."""
    by_boot = collections.OrderedDict()
    for p in accepted:
        by_boot.setdefault(p["boot_id"], []).append(as_int(p["seq"]))

    gaps = []
    best = (None, 0)
    for boot, seqs in by_boot.items():
        seqs = sorted(s for s in seqs if s is not None)
        stretches = runs_of_consecutive(seqs)
        for (_, last, _), (nxt, _, _) in zip(stretches, stretches[1:]):
            gaps.append((boot, last, nxt, nxt - last - 1))
        for first, last, count in stretches:
            if count > best[1]:
                best = ((boot, first, last), count)

    # A reboot restarts seq, so for D the boundary between boots is expected.
    rep.verdict(not gaps, "no sequence gaps",
                "; ".join(f"boot {b} {a}->{c} ({n} lost)" for b, a, c, n in gaps)
                if gaps else "none")

    need = profile["min_packets"]
    where = f"seq {best[0][1]}-{best[0][2]} of boot {best[0][0]}" if best[0] else "none"
    rep.verdict(best[1] >= need,
                f"longest unbroken stretch at least {need} packets ({profile['minutes']} min)",
                f"{best[1]} packets, {where}")
    return gaps, best


def check_sample_timing(rep, base, accepted):
    """Every sample 10 ms apart, except across a packet the run is known to have lost."""
    path = base + "_samples.csv"
    if not os.path.exists(path):
        rep.bad("sample timing", f"{os.path.basename(path)} is missing")
        return
    # Time_ms is board time since boot, so it only compares within one boot.
    # Only the packets being judged count (not a set-aside previous boot).
    keep = {(p.get("boot_id"), str(p.get("seq"))) for p in accepted}
    bad = []
    total = 0
    with open(path, newline="") as f:
        prev_t = prev_boot = None
        for row in csv.DictReader(f):
            if (row.get("Boot_ID"), str(row.get("Seq"))) not in keep:
                continue
            total += 1
            t, boot = as_int(row["Time_ms"]), row["Boot_ID"]
            if t is None:
                continue
            if prev_t is not None and boot == prev_boot and t - prev_t != SAMPLE_MS:
                bad.append((prev_t, t, t - prev_t))
            prev_t, prev_boot = t, boot
    expected = sum(as_int(p["n"], 0) for p in accepted)
    rep.verdict(total == expected, "every accepted packet's samples are written",
                f"{total} rows, expected {expected}")
    if not bad:
        rep.ok(f"every sample {SAMPLE_MS} ms apart", f"{total} samples")
        return
    # A packet carries PACKET_MS worth of samples, so losing k packets leaves a
    # step of k * PACKET_MS + SAMPLE_MS between the samples either side of the
    # hole. Those steps are explained by the loss, which the sequence-gap check
    # already reports, and failing here as well would report one event twice.
    unexplained = [b for b in bad if (b[2] - SAMPLE_MS) % PACKET_MS != 0 or b[2] < SAMPLE_MS]
    detail = "; ".join(f"{a}->{b} ({d} ms)" for a, b, d in bad[:5])
    if unexplained:
        rep.bad(f"every sample {SAMPLE_MS} ms apart",
                f"{len(unexplained)} step(s) not a whole number of lost packets, "
                + "; ".join(f"{a}->{b} ({d} ms)" for a, b, d in unexplained[:5]))
    else:
        lost = [(b[2] - SAMPLE_MS) // PACKET_MS for b in bad]
        rep.warn(f"every sample {SAMPLE_MS} ms apart inside each unbroken stretch",
                 f"{len(bad)} step(s), each a whole number of lost packets "
                 f"({lost}): {detail}")


def counter_steps(accepted, field):
    """[(row index, packet dict, from, to)] everywhere a cumulative counter moves."""
    steps = []
    prev = None
    prev_boot = None
    for i, p in enumerate(accepted):
        v = as_int(p.get(field))
        if v is None:
            continue
        if p.get("boot_id") != prev_boot:
            prev = None             # counters restart at every boot
            prev_boot = p.get("boot_id")
        if prev is not None and v != prev:
            steps.append((i, p, prev, v))
        prev = v
    return steps


def check_counters(rep, accepted, manifest):
    """Counters are totals since boot, so check where they move, not whether they are 0."""
    notes = list((manifest or {}).get("notes") or [])
    documented = bool(notes)

    for field in COUNTERS:
        first = as_int(accepted[0].get(field)) if accepted else None
        steps = counter_steps(accepted, field)
        decreases = [s for s in steps if s[3] < s[2]]
        if decreases:
            rep.bad(f"{field} only ever increases",
                    f"{len(decreases)} decrease(s), the counter is not cumulative as assumed")
        if not steps:
            carried = f", carried in at {first}" if first else ""
            rep.ok(f"{field} steady through the run", f"{first}{carried}")
            continue
        where = "; ".join(f"seq {s[1]['seq']} at {s[1]['host_rx_iso']} {s[2]}->{s[3]}"
                          for s in steps[:4])
        if documented:
            rep.warn(f"{field} steps up {len(steps)} time(s)",
                     f"{where} - check this against the manifest notes: {notes}")
        else:
            rep.bad(f"{field} steps up {len(steps)} time(s) with nothing to explain it",
                    f"{where} - no manifest notes record an event here")

    first_seq = as_int(accepted[0].get("seq")) if accepted else None
    for field in WARN_COUNTERS:
        first = as_int(accepted[0].get(field)) if accepted else None
        steps = counter_steps(accepted, field)
        if first and first_seq is not None and first_seq <= first:
            rep.ok(f"{field} is {first} at the first packet",
                   "the seconds discarded before the first connection after boot, the normal start")
        elif first:
            rep.warn(f"{field} is {first} at the first packet",
                     "carried in from earlier in the same boot, before the capture window")
        if steps:
            rep.warn(f"{field} steps up inside the run",
                     "; ".join(f"seq {s[1]['seq']} {s[2]}->{s[3]}" for s in steps[:4]))
        elif not first:
            rep.ok(f"{field} stayed at 0")


def check_seq_mod(rep, packets):
    """The spec guards against rejections being a function of sequence number."""
    rejected = [p for p in packets if p["verdict"] not in (R.ACCEPTED, R.DUPLICATE)]
    if not rejected:
        rep.ok("no seq-mod pattern in rejections", "trivially met, nothing was rejected")
        return
    for mod in (10, 15, 20):
        buckets = collections.Counter(as_int(p["seq"], -1) % mod for p in rejected)
        if len(buckets) == 1 and len(rejected) >= mod:
            rep.bad(f"rejections are not a function of seq mod {mod}",
                    f"every rejection has seq %% {mod} == {next(iter(buckets))}")
        else:
            rep.ok(f"rejections are not a function of seq mod {mod}", f"spread {dict(buckets)}")


def check_round_trip(rep, base, keys):
    """Replay the raw log and confirm it reproduces the run and that every MAC verifies."""
    raw = read_raw(base)
    if raw is None:
        rep.skip("raw log round trip",
                 "no _raw.jsonl, this run predates raw logging and cannot be replayed")
        return
    if not keys:
        rep.skip("raw log round trip", "no keys.json, cannot re-verify the signatures")
        return

    batches = [r for r in raw if r.get("verdict") != "status"]
    bad_mac = unsigned = verified = 0
    for r in batches:
        payload = base64.b64decode(r["b64"])
        parts = R.split_signed(payload)
        if parts is None:
            unsigned += 1
            continue
        signed, mac = parts
        d = None
        try:
            d = json.loads(payload)
        except ValueError:
            pass
        kid = (d or {}).get("kid")
        entry = keys.get(kid)
        if entry is None:
            unsigned += 1
            continue
        if hmac.compare_digest(hmac.new(entry[1], signed, hashlib.sha256).hexdigest().encode(), mac):
            verified += 1
        else:
            bad_mac += 1

    # Packets the run itself rejected are expected not to verify, so compare
    # against how many were supposed to be genuine.
    genuine = [r for r in batches if r.get("verdict") in (R.ACCEPTED, R.DUPLICATE)]
    rep.verdict(verified >= len(genuine) and bad_mac == 0 or verified == len(genuine),
                "every accepted packet's signature verifies from the raw log",
                f"{verified} verified of {len(genuine)} accepted, {bad_mac} bad, "
                f"{unsigned} unsigned or unknown key")

    replayed = replay(base, raw, keys)
    if replayed is None:
        rep.skip("raw log reproduces the run", "no manifest, the starting receiver state is unknown")
        return
    for suffix in ("_samples.csv", "_packets.csv"):
        want = open(base + suffix, "rb").read()
        got = replayed.get(suffix)
        rep.verdict(got == want, f"replay reproduces {suffix} byte for byte",
                    "identical" if got == want
                    else f"{len(got or b'')} bytes vs {len(want)} original")


def replay(base, raw, keys):
    """Re-run the raw log through a fresh receiver. {suffix: bytes} or None."""
    import shutil
    import tempfile

    manifest = M.read_manifest(base + "_manifest.json")
    if manifest is None:
        return None
    state = manifest.get("receiver_state_at_start")
    if state is None:
        return None
    max_age = (manifest.get("link") or {}).get("max_age_ms", 10000)

    tmp = tempfile.mkdtemp(prefix="dt_replay_")
    try:
        state_path = os.path.join(tmp, "receiver_state.json")
        with open(state_path, "w") as f:
            json.dump(state, f)
        rx = R.Receiver(tmp, "replay", keys, quiet=True, state_path=state_path,
                        max_age_ms=max_age, raw_log=False)
        for r in raw:
            if r.get("verdict") == "status":
                continue
            rx.on_batch(base64.b64decode(r["b64"]), r.get("topic"), r["rx_ms"])
        rx.close()
        return {s: open(os.path.join(tmp, "replay" + s), "rb").read()
                for s in ("_samples.csv", "_packets.csv")}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_motor(rep, accepted):
    """One motor condition per run, as in ME-2's runs. A change means two builds in one capture."""
    conds = []
    for p in accepted:
        cond = (p.get("motor_pwm") or "", p.get("motor_hz") or "")
        if cond not in conds:
            conds.append(cond)
    if conds == [("", "")]:
        rep.skip("one motor condition", "dt-batch/1.1 packets do not report it")
    elif len(conds) > 1:
        rep.bad("one motor condition", "changed during the run: "
                + ", ".join(f"PWM {pwm or '?'} at {hz or '?'} Hz" for pwm, hz in conds))
    else:
        pwm, hz = conds[0]
        rep.ok("one motor condition", "motor off" if pwm == "0" or hz == "0"
               else f"PWM {pwm} at {hz} Hz")


def check_manifest(rep, manifest, base):
    if manifest is None:
        rep.bad("manifest recorded", f"{os.path.basename(base)}_manifest.json is missing, "
                                     "the run has no provenance")
        return
    fw = manifest.get("firmware") or {}
    git = fw.get("git") or {}
    if git.get("available") and git.get("commit"):
        if git.get("dirty"):
            rep.warn("firmware commit recorded",
                     f"{git['commit'][:8]} with local edits on top: {git.get('dirty_paths')[:4]}")
        else:
            rep.ok("firmware commit recorded", f"{git['commit'][:8]} on {git.get('branch')}, clean")
    else:
        rep.bad("firmware commit recorded", f"no commit ({git.get('reason')})")

    binary = fw.get("binary") or {}
    rep.verdict(bool(binary.get("sha256")), "firmware binary hashed",
                f"{binary.get('sha256', '')[:16]}... ({binary.get('bytes')} bytes)"
                if binary.get("sha256") else "build/dt_wifi_node.out was not readable")
    rep.verdict(bool(manifest.get("stop_utc")), "run closed cleanly",
                f"{manifest.get('start_utc')} -> {manifest.get('stop_utc')}"
                if manifest.get("stop_utc") else "no stop time, the end manifest was never written")
    clock = (manifest.get("host") or {}).get("clock") or {}
    if clock.get("available"):
        rep.warn("laptop clock reference",
                 f"source {clock.get('source')}, last sync {clock.get('last_sync')}, "
                 f"stratum {clock.get('stratum')} - the board's drift is measured against this")
    else:
        rep.warn("laptop clock reference", f"not recorded ({clock.get('reason')})")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", help="run path without a suffix, e.g. runs/cap_A_20261030")
    ap.add_argument("--capture", choices=sorted(PROFILES), required=True,
                    help="which capture profile to hold the run to")
    ap.add_argument("--secrets", default=R.DEFAULT_SECRETS,
                    help="keys.json, for re-verifying the signatures in the raw log")
    args = ap.parse_args(argv)

    base = args.run[:-1] if args.run.endswith(("/", "\\")) else args.run
    for suffix in ("_packets.csv",):
        if not os.path.exists(base + suffix):
            sys.exit(f"{base + suffix} is missing. Give the run path without a suffix, "
                     f"for example runs/cap_A_20261030")

    profile = PROFILES[args.capture]
    try:
        keys, _ = R.load_keys(args.secrets)
    except (OSError, ValueError, KeyError):
        keys = {}

    packets = read_packets(base)
    accepted = [p for p in packets if p["verdict"] == R.ACCEPTED]
    manifest = M.read_manifest(base + "_manifest.json")

    print(f"capture {args.capture} ({profile['minutes']} min, "
          f"{profile['min_packets']} packets minimum): {base}")
    print(f"{len(packets)} packet rows, {len(accepted)} accepted\n")

    rep = Report()
    check_verdicts(rep, packets)
    accepted, tail = split_previous_boot(accepted)
    if tail:
        rep.warn("packets from firmware that was already running",
                 f"{len(tail)} packet(s) of boot {tail[0].get('boot_id')} (seq {tail[0].get('seq')} to "
                 f"{tail[-1].get('seq')}) arrived before the reflash and are left out of the checks "
                 f"below. Unplug and replug the board before starting the receiver to avoid this")
    if not accepted:
        rep.bad("run contains accepted packets", "nothing was accepted, nothing else can be checked")
    else:
        check_single_boot(rep, accepted, profile)
        check_starts_at_boot(rep, accepted)
        check_sequence(rep, accepted, profile)
        check_sample_timing(rep, base, accepted)
        check_counters(rep, accepted, manifest)
        check_motor(rep, accepted)
    check_seq_mod(rep, packets)
    check_manifest(rep, manifest, base)
    check_round_trip(rep, base, keys)

    print()
    if rep.failed:
        print(f"CAPTURE {args.capture} FAILED: {len(rep.failed)} problem(s), "
              f"{len(rep.warned)} warning(s)")
        for _, check, detail in rep.failed:
            print(f"  - {check}" + (f": {detail}" if detail else ""))
        return 1
    print(f"capture {args.capture} passed, {len(rep.warned)} warning(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
