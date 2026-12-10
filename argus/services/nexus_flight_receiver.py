#!/usr/bin/env python3
"""Lightweight UDP flight-recorder receiver for Argus's Pi.

Listens on UDP :19112, accepts datagrams only from Nexus (192.168.100.106),
and appends each JSON line with os.fdatasync() to a bounded rotating log
(/home/argus/nexus_flight_recorder.jsonl, rotates at 5 MiB -> .1).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import signal
import socket
import sys

DEFAULT_ALLOWED_SRC = "192.168.100.106"
DEFAULT_PORT = 19112
DEFAULT_OUT = Path("/home/argus/nexus_flight_recorder.jsonl")
MAX_BYTES = 5 * 1024 * 1024


def main() -> int:
    ap = argparse.ArgumentParser(description="Receive Nexus 1s flight-recorder UDP packets")
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--allow", default=DEFAULT_ALLOWED_SRC)
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    args = ap.parse_args()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    backup = Path(str(out) + ".1")
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((args.bind, args.port))
    sock.settimeout(1.0)

    running = True

    def _stop(_signum, _frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    print(f"nexus-flight-receiver: listening udp://{args.bind}:{args.port} allow={args.allow} -> {out}", flush=True)
    try:
        while running:
            try:
                data, addr = sock.recvfrom(8192)
            except socket.timeout:
                continue
            if args.allow and addr[0] != args.allow:
                continue
            if not data or len(data) > 4096:
                continue
            if not data.endswith(b"\n"):
                data += b"\n"
            try:
                if os.fstat(fd).st_size >= MAX_BYTES:
                    os.close(fd)
                    if backup.exists():
                        backup.unlink()
                    out.replace(backup)
                    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
                os.write(fd, data)
                os.fdatasync(fd)
            except OSError:
                pass
    finally:
        sock.close()
        os.close(fd)
    return 0


if __name__ == "__main__":
    sys.exit(main())
