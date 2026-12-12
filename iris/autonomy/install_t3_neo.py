#!/usr/bin/env python3
"""Staged, reversible install packet for Council #3 T3 (Iris-1 two-way Forge talk + consent
channel on Neo). Root-free: installs under /home/iris/ over pinned SSH.

  install_t3_neo.py preflight | install | verify | rollback

DO NOT run `install` until:
  1. Dushich has reviewed this packet (one-review rule);
  2. Aria has renamed Neo login 'noob' -> 'iris' and installed/verified the Neo NRP broker packet (T0 dc3a1343).

Files (source -> Neo, mode):
  common/forge_talk/forge_outbox.py -> /home/iris/iris-noobia/tools/forge_say.py  0755

Directories created on Neo (mode 0700):
  /home/iris/.local/state/noobia/forge-talk/{outbox,results}

No ESP32 firmware flash, no root/sudo, no new listening port, no key stored on Neo,
and no modification to Iris's live relay, camera, or microphone paths.
Rollback removes only /home/iris/iris-noobia/tools/forge_say.py and preserves any
recorded outbox/results history as provenance evidence.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shlex
import subprocess
import sys

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
HOST = os.environ.get("IRIS_NEO_HOST", "iris@127.0.0.1")
PORT = os.environ.get("IRIS_NEO_PORT", "2222")
HOST_KEY_ALIAS = os.environ.get("IRIS_NEO_HOST_KEY_ALIAS", "10.42.77.28")
SSH_KEY = os.environ.get("IRIS_NEO_SSH_KEY", "/home/aria/.ssh/noobia_neo")

SRC_OUTBOX = NOOBIA / "common/forge_talk/forge_outbox.py"
DST_TOOL = "/home/iris/iris-noobia/tools/forge_say.py"
OUTBOX_DIR = "/home/iris/.local/state/noobia/forge-talk"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def remote(command: str, data: bytes | None = None, timeout: int = 25) -> subprocess.CompletedProcess:
    argv = [
        "ssh", "-i", SSH_KEY, "-p", PORT,
        "-o", "BatchMode=yes",
        "-o", "IdentitiesOnly=yes",
        "-o", "StrictHostKeyChecking=yes",
        "-o", "ConnectTimeout=5",
    ]
    if HOST_KEY_ALIAS:
        argv += ["-o", f"HostKeyAlias={HOST_KEY_ALIAS}"]
    argv += [HOST, command]
    return subprocess.run(argv, input=data, capture_output=True, timeout=timeout, check=False)


def out(run: subprocess.CompletedProcess) -> str:
    return (run.stdout + run.stderr).decode(errors="replace").strip()


def preflight() -> bool:
    if not SRC_OUTBOX.is_file():
        print(f"FAIL missing source: {SRC_OUTBOX}")
        return False
    cmd = (
        "echo HOST=$(hostname); "
        "command -v python3 >/dev/null && python3 --version; "
        "df -Pm /home/iris | awk 'NR==2{print \"FREE_MB=\"$4}'; "
        "free -m | awk '/Mem:/{print \"RAM_AVAIL_MB=\"$7}'; "
        "cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null | awk '{print \"TEMP_MC=\"$1}' || true; "
        "uptime; "
        "pgrep -af iris-senses-relay.py || echo RELAY=not_running; "
        "test -x /home/iris/irisctl-usb && echo IRISCTL=present || echo IRISCTL=missing"
    )
    run = remote(cmd)
    text = out(run)
    print(text)
    if run.returncode != 0:
        print("FAIL pinned SSH preflight failed")
        return False
    ok = ("Python 3." in text) and ("FREE_MB=" in text)
    if not ok:
        print("FAIL preflight missing python3 or disk check")
    return ok


def install() -> int:
    if not preflight():
        print("preflight failed; nothing installed")
        return 2
    expected = sha256(SRC_OUTBOX)
    q_dst = shlex.quote(DST_TOOL)
    q_box = shlex.quote(OUTBOX_DIR)
    cmd = (
        f"mkdir -p $(dirname {q_dst}) {q_box}/outbox {q_box}/results && "
        f"chmod 700 {q_box} {q_box}/outbox {q_box}/results && "
        f"cat > {q_dst}.new && chmod 755 {q_dst}.new && mv {q_dst}.new {q_dst} && "
        f"sha256sum {q_dst}"
    )
    run = remote(cmd, data=SRC_OUTBOX.read_bytes())
    text = out(run)
    ok = run.returncode == 0 and expected in text
    print(("ok   " if ok else "FAIL ") + text)
    return 0 if ok else 1


def verify() -> int:
    expected = sha256(SRC_OUTBOX)
    q_dst = shlex.quote(DST_TOOL)
    q_box = shlex.quote(OUTBOX_DIR)
    cmd = (
        f"sha256sum {q_dst} && "
        f"stat -c '%a %n' {q_dst} {q_box} && "
        f"python3 {q_dst} --help | head -n 1"
    )
    run = remote(cmd)
    text = out(run)
    print(text)
    ok = run.returncode == 0 and expected in text and "755 " in text and "700 " in text
    print("VERIFY PASS" if ok else "VERIFY FAIL")
    return 0 if ok else 1


def rollback() -> int:
    q_dst = shlex.quote(DST_TOOL)
    run = remote(f"rm -f {q_dst} {q_dst}.new && echo REMOVED {q_dst}")
    print(out(run))
    return 0 if run.returncode == 0 else 1


def main(argv: list[str]) -> int:
    action = argv[0] if argv else ""
    if action == "preflight":
        return 0 if preflight() else 2
    if action == "install":
        return install()
    if action == "verify":
        return verify()
    if action == "rollback":
        return rollback()
    print("usage: install_t3_neo.py preflight | install | verify | rollback", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
