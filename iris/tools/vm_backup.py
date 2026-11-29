#!/usr/bin/env python3
"""Read and validate Iris's exact stored autorun VM over Neo's private USB link."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(ROOT / "esp/common/tools"))
from noob_vm_asm import validate  # noqa: E402

SSH = ["ssh", "-i", "/home/aria/.ssh/noobia_neo", "-o", "BatchMode=yes",
       "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes",
       "-o", "ConnectTimeout=5", "noob@10.42.77.28"]
REMOTE = "/home/noob/irisctl-usb --timeout 8"
SNAPSHOT = "/programs/runtime_last.nvm"


def usb(command: str) -> str:
    result = subprocess.run(SSH + [REMOTE + " " + command], capture_output=True,
                            text=True, timeout=20, check=True)
    line = result.stdout.strip()
    if " OK " not in line or not line.startswith("NRP/1 "):
        raise ValueError("Iris did not return a successful NRP reply")
    return line


def parse_chunk(reply: str, offset: int) -> tuple[bytes, int, bool]:
    match = re.search(r"\bdetail=path=/programs/runtime_last\.nvm offset=(\d+) "
                      r"size=(\d+) data=([0-9A-Fa-f]*) eof=([01])$", reply)
    if not match or int(match[1]) != offset:
        raise ValueError("unexpected SD_READ reply")
    data = bytes.fromhex(match[3])
    size = int(match[2])
    if offset + len(data) > size or (match[4] == "1") != (offset + len(data) == size):
        raise ValueError("inconsistent snapshot size")
    return data, size, match[4] == "1"


def read_snapshot(call=usb) -> bytes:
    status = call("call VM_LAST_STATUS")
    match = re.search(r"\bdetail=stored=1 bytes=(\d+) autorun=([01])", status)
    if not match:
        raise ValueError("no stored VM snapshot")
    expected = int(match[1])
    if not 1 <= expected <= 1024:
        raise ValueError("unexpected VM size")
    pieces = bytearray()
    while len(pieces) < expected:
        chunk, size, eof = parse_chunk(
            call(f"call-mixed SD_READ {len(pieces)} 512 {SNAPSHOT}"), len(pieces))
        if size != expected or not chunk:
            raise ValueError("snapshot changed during read")
        pieces += chunk
        if eof:
            break
    if len(pieces) != expected:
        raise ValueError("incomplete VM snapshot")
    validate(bytes(pieces))
    # Refuse a backup if the active VM size disagrees with the stored image.
    active = call("status")
    running = re.search(r"\bbytes=(\d+)", active)
    if not running or int(running[1]) != expected:
        raise ValueError("stored and active VM sizes disagree")
    return bytes(pieces)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = read_snapshot()
    args.output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if args.output.exists():
        raise SystemExit("refusing to overwrite an existing VM backup")
    with args.output.open("xb") as out:
        out.write(data)
    args.output.chmod(0o600)
    print(json.dumps({"path": str(args.output), "bytes": len(data),
                      "sha256": hashlib.sha256(data).hexdigest()}))


if __name__ == "__main__":
    main()
