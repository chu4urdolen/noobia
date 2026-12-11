#!/usr/bin/env python3
"""Early-boot clock recorder (Watcher stage 1.2): what the clock said before NTP corrected it.

A Pi 5 without an RTC battery boots at the epoch; systemd then sets the clock to the
mtime of the timesync clock file, which is roughly when the machine went dark. This
oneshot runs before systemd-timesyncd and writes one small JSON record per boot, so the
wire sense can later report the boot offset and how long the machine was off. It reads
two files and the clock; it writes only its own record.

  boot_clock.py --out /noobia/argus/data/watcher/boot_clock.json
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.senses.base import BOOT_ID, boot_id  # noqa: E402

SAVED_CLOCK = "/var/lib/systemd/timesync/clock"


def snapshot(saved_clock: str = SAVED_CLOCK, boot_file: str = BOOT_ID, now=time.time, uptime=None) -> dict:
    up = uptime() if uptime else float(Path("/proc/uptime").read_text().split()[0])
    try:
        saved = os.stat(saved_clock).st_mtime
    except OSError:
        saved = None
    return {"boot": boot_id(boot_file), "realtime": now(), "uptime": up, "saved_clock": saved}


def write(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record) + "\n")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    try:
        record = snapshot()
        write(Path(args.out), record)
    except Exception as exc:  # one honest line, never a traceback; boot goes on
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        return 1
    print(json.dumps({"ok": True, **record}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
