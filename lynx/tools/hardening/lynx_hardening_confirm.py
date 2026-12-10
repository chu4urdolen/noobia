#!/usr/bin/env python3
"""Nexus side of NA-71: confirm Lynx's boot hardening from a NEW SSH session.

Each run opens one fresh SSH session (that it succeeds proves the firewall still lets
Nexus in), reads both statuses, and confirms only what is `pending`. Anything already
active or off is left alone. Run by noobia-lynx-hardening-confirm.timer every 5 min.
Output: one JSON line. Exit 0 also when Lynx is offline (nothing to do then).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
REMOTE = r'''
fw=$(/usr/local/sbin/lynx-firewall-legacy status 2>/dev/null | head -1)
sc=$(/usr/local/sbin/lynx-sysctl-trial status 2>/dev/null | head -1)
case "$sc" in *pending*) /usr/local/sbin/lynx-sysctl-trial confirm >/dev/null 2>&1 && sc=confirmed || sc="confirm-failed";; esac
case "$fw" in pending) /usr/local/sbin/lynx-firewall-legacy confirm >/dev/null 2>&1 && fw=confirmed || fw="confirm-failed";; esac
printf 'sysctl=%s firewall=%s\n' "$(printf %s "$sc" | tr ' ' _ | cut -c1-40)" "$fw"
'''


def ssh_argv(ip: str, port: str) -> list[str]:
    sys.path.insert(0, str(NOOBIA / "lynx/tools"))
    from lynx_wifi_v19_contact import ssh_command
    argv = ssh_command(ip, "sh -s")
    argv[-2:-2] = ["-p", port]
    return argv


def parse(out: str) -> dict:
    res = {}
    for word in out.split():
        if "=" in word:
            k, v = word.split("=", 1)
            res[k] = v
    return res


def main() -> int:
    ip = os.environ.get("LYNX_IP", "192.168.100.107")
    try:
        r = subprocess.run(ssh_argv(ip, "2222"), input=REMOTE, capture_output=True, text=True, timeout=40)
    except subprocess.TimeoutExpired:
        print(json.dumps({"ok": True, "lynx": "unreachable", "note": "timeout; pending pieces revert by themselves"}))
        return 0
    if r.returncode == 255:
        print(json.dumps({"ok": True, "lynx": "unreachable", "note": "pending pieces revert by themselves"}))
        return 0
    state = parse(r.stdout)
    ok = r.returncode == 0 and "confirm-failed" not in state.values()
    print(json.dumps({"ok": ok, "lynx": "reachable", **state}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
