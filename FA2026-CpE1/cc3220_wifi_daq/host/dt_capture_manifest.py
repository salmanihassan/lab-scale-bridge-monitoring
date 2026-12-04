#!/usr/bin/env python3
"""
Records the conditions a capture was taken under, as <name>_manifest.json.

The Week 10 clean capture spec asks for the firmware commit, the key version,
the broker, the receiver's clock state, the access point, the start and stop
times and every reboot or restart. This writes all of that down so a dataset
can be traced back to what produced it.

Two things here are not obvious:

  * The commit hash is not enough on its own. build/dt_wifi_node.out is in
    .gitignore, so the commit does not pin the binary that was flashed. The
    SHA-256 of the .out is what identifies the firmware that actually ran, and the
    commit tells you which source it was built from.

  * The receiver's state file is copied in at the start. missing_before and
    new_boot are computed from it, the receiver rewrites it as packets arrive,
    and it is shared by every run in an --out-dir. Once a run is over the file
    no longer describes how that run began, so a replay cannot reproduce the
    run without this copy.

The manifest is written twice: once at the start, with everything known before
the first packet, and once at the end, adding the stop time and the run totals.
dt_receiver.py does both automatically. Run it by hand to re-record provenance
for a run that was taken without it:

  py dt_capture_manifest.py --name cap_A_20261030 --phase start
  py dt_capture_manifest.py --name cap_A_20261030 --phase end

To record an event while the receiver is running, or after it has stopped,
use --phase note. It only appends a time-stamped note and leaves the stop time
and the run totals alone (running --phase end by hand would replace them):

  py dt_capture_manifest.py --name cap_D_20261030 --phase note --note "board reflashed"

The Windows-only probes (w32tm, netsh) record why they are missing rather than
failing, so this runs anywhere the tests do.
"""

import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
MANIFEST_VERSION = 1

# What the firmware identity is made of. The .out is the binary that ran, the
# sources are what it was built from, and the host scripts decide what was recorded.
FIRMWARE_BINARY = os.path.join("build", "dt_wifi_node.out")
HASHED_DIRS = [("src", (".c", ".h")), ("host", (".py",))]
HASHED_FILES = ["makefile", "dt_wifi.syscfg", "network_config.h", "secrets.h"]


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_file(path):
    """(sha256 hex, size in bytes) or (None, None) if it cannot be read."""
    h = hashlib.sha256()
    size = 0
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
                size += len(chunk)
    except OSError:
        return None, None
    return h.hexdigest(), size


def hash_file_entry(project, rel):
    digest, size = sha256_file(os.path.join(project, rel))
    if digest is None:
        return {"sha256": None, "missing": True}
    mtime = os.path.getmtime(os.path.join(project, rel))
    return {"sha256": digest, "bytes": size,
            "mtime_utc": datetime.fromtimestamp(mtime, timezone.utc).isoformat(timespec="seconds")}


def hash_sources(project=PROJECT):
    """{relative path: {sha256, bytes, mtime}} for everything that defines a capture.

    secrets.h and network_config.h are hashed but never read: the hash says
    which key generation was in the build without revealing the key.
    """
    out = {}
    for sub, exts in HASHED_DIRS:
        root = os.path.join(project, sub)
        for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
            if name.endswith(exts) and os.path.isfile(os.path.join(root, name)):
                rel = f"{sub}/{name}"
                out[rel] = hash_file_entry(project, rel)
    for rel in HASHED_FILES:
        if os.path.isfile(os.path.join(project, rel)):
            out[rel] = hash_file_entry(project, rel)
    return out


def run_cmd(args, cwd=None, timeout=15):
    """(stdout text, None) or (None, reason). Never raises."""
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"{args[0]} could not be run ({exc})"
    if p.returncode != 0:
        return None, f"{args[0]} exited {p.returncode}"
    return p.stdout.decode(errors="replace"), None


def git_state(project=PROJECT):
    """Commit the firmware source is at, and whether this folder has edits on top."""
    commit, why = run_cmd(["git", "rev-parse", "HEAD"], cwd=project)
    if commit is None:
        return {"available": False, "reason": why}
    status, why = run_cmd(["git", "status", "--porcelain", "--", project], cwd=project)
    dirty = None if status is None else [l[3:].strip() for l in status.splitlines() if l.strip()]
    branch, _ = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=project)
    return {"available": True,
            "commit": commit.strip(),
            "branch": branch.strip() if branch else None,
            "dirty": bool(dirty) if dirty is not None else None,
            "dirty_paths": dirty or []}


def _key(name):
    return name.strip().lower().replace(" ", "_")


def parse_first_colon(text):
    """{key: value} splitting each line at its first colon. For w32tm's "Key: value"."""
    fields = {}
    for line in text.splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            fields[_key(k)] = v.strip()
    return fields


# netsh aligns its colons with padding. A nested line like
#     BSSID: aa:bb:..,  Band: 6 GHz,  Channel: 5
# under "Colocated APs" has no padding, and splitting it at the first colon
# would overwrite the real values. Requiring two spaces before the colon keeps
# only the aligned top-level fields.
ALIGNED = re.compile(r"^\s{2,}(?P<key>\S.*?)\s{2,}:\s*(?P<value>.*?)\s*$")


def parse_aligned(text):
    fields = {}
    for line in text.splitlines():
        m = ALIGNED.match(line)
        if m:
            fields[_key(m.group("key"))] = m.group("value")
    return fields


def clock_state():
    """What the laptop's clock is synchronised to (w32tm). The board is timed against it."""
    if platform.system() != "Windows":
        return {"available": False, "reason": f"w32tm is Windows only, this is {platform.system()}"}
    text, why = run_cmd(["w32tm", "/query", "/status"])
    if text is None:
        return {"available": False, "reason": why}
    fields = parse_first_colon(text)
    return {"available": True, "source": fields.get("source"),
            "last_sync": fields.get("last_successful_sync_time"),
            "stratum": fields.get("stratum"),
            "offset": fields.get("phase_offset"),
            "raw": text.strip().splitlines()}


def wifi_state():
    """The access point in use. The network is part of the recorded conditions."""
    if platform.system() != "Windows":
        return {"available": False, "reason": f"netsh is Windows only, this is {platform.system()}"}
    text, why = run_cmd(["netsh", "wlan", "show", "interfaces"])
    if text is None:
        return {"available": False, "reason": why}
    fields = parse_aligned(text)
    return {"available": True, "ssid": fields.get("ssid"),
            "bssid": fields.get("ap_bssid") or fields.get("bssid"),
            "channel": fields.get("channel"), "band": fields.get("band"),
            "radio_type": fields.get("radio_type"), "signal": fields.get("signal"),
            "authentication": fields.get("authentication"),
            "raw": text.strip().splitlines()}


def manifest_path(out_dir, name):
    return os.path.join(out_dir, name + "_manifest.json")


def read_manifest(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2, sort_keys=False)
        f.write("\n")
    os.replace(tmp, path)


def write_start(out_dir, name, link=None, receiver_state=None, notes=(), project=PROJECT):
    """Record everything known before the first packet. Must run before the run starts."""
    path = manifest_path(out_dir, name)
    binary = hash_file_entry(project, FIRMWARE_BINARY)
    data = {
        "manifest_version": MANIFEST_VERSION,
        "name": name,
        "out_dir": os.path.abspath(out_dir),
        "start_utc": utc_now(),
        "stop_utc": None,
        "firmware": {
            "binary_path": FIRMWARE_BINARY,
            "binary": binary,
            "git": git_state(project),
            "files": hash_sources(project),
        },
        "link": link or {},
        "host": {
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "clock": clock_state(),
            "wifi": wifi_state(),
        },
        # Why this is here: see the module docstring.
        "receiver_state_at_start": receiver_state if receiver_state is not None else {},
        "notes": list(notes),
        "totals": None,
    }
    _write(path, data)
    return path, data


def write_end(out_dir, name, totals=None, notes=(), project=PROJECT):
    """Add the stop time and the run totals. Falls back to a start write if none exists."""
    path = manifest_path(out_dir, name)
    data = read_manifest(path)
    if data is None:
        path, data = write_start(out_dir, name, project=project)
        data["notes"].append("start manifest was missing, written at the end instead")
    data["stop_utc"] = utc_now()
    data["totals"] = totals or {}
    data["notes"] = list(data.get("notes") or []) + list(notes)
    data["host"]["clock_at_end"] = clock_state()
    _write(path, data)
    return path, data


def add_notes(out_dir, name, notes=()):
    """Append time-stamped notes, touching nothing else in the manifest."""
    path = manifest_path(out_dir, name)
    data = read_manifest(path)
    if data is None:
        raise SystemExit(f"{path} does not exist yet. Start the receiver for this run first.")
    stamp = utc_now()
    data["notes"] = list(data.get("notes") or []) + [f"{stamp} {n}" for n in notes]
    _write(path, data)
    return path, data


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", default="runs")
    ap.add_argument("--name", required=True, help="the run name, as given to dt_receiver.py")
    ap.add_argument("--phase", choices=("start", "end", "note"), default="start",
                    help="note: append time-stamped --note text only")
    ap.add_argument("--note", action="append", default=[],
                    help="free text, repeatable: reboots, restarts, anything done near the bench")
    ap.add_argument("--broker", help="broker address, recorded as given")
    ap.add_argument("--port", type=int)
    ap.add_argument("--plain", action="store_true", help="record the link as stage 2a, no TLS")
    ap.add_argument("--device", help="device id")
    ap.add_argument("--kid", help="key id in use")
    args = ap.parse_args(argv)

    link = {k: v for k, v in (("broker", args.broker), ("port", args.port),
                              ("tls", not args.plain), ("device_id", args.device),
                              ("kid", args.kid)) if v is not None}
    if args.phase == "note":
        if not args.note:
            raise SystemExit("--phase note needs at least one --note")
        path, data = add_notes(args.out_dir, args.name, args.note)
        for n in data["notes"][-len(args.note):]:
            print(f"note added to {path}: {n}")
        return 0
    if args.phase == "start":
        path, data = write_start(args.out_dir, args.name, link=link, notes=args.note)
    else:
        path, data = write_end(args.out_dir, args.name, notes=args.note)

    fw = data["firmware"]
    git = fw["git"]
    print(f"{args.phase} manifest written to {path}")
    if git.get("available"):
        state = "clean" if git.get("dirty") is False else "WITH LOCAL EDITS"
        print(f"  firmware source  : {git['commit'][:8]} on {git.get('branch')} ({state})")
    else:
        print(f"  firmware source  : no commit recorded ({git.get('reason')})")
    if fw["binary"].get("sha256"):
        print(f"  firmware binary  : {fw['binary']['sha256'][:16]}... "
              f"({fw['binary']['bytes']} bytes, built {fw['binary']['mtime_utc']})")
    else:
        print(f"  firmware binary  : {FIRMWARE_BINARY} is missing, nothing pins what was flashed")
    clock = data["host"]["clock"]
    print(f"  laptop clock     : {clock.get('source') if clock.get('available') else clock.get('reason')}")
    wifi = data["host"]["wifi"]
    print(f"  network          : {wifi.get('ssid') if wifi.get('available') else wifi.get('reason')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
