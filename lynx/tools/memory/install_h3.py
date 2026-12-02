#!/usr/bin/env python3
"""Packet LNX-H3: Lynx's autonomy daemon on the one config (noob.json v2).

Run from Nexus (/noobia). Bounded, printed, nothing reboots. See
INSTALL-PACKET-LNX-H3-AUTONOMYD.md and common/autonomy/HARNESS.md.

    install_h3.py preflight   read-only: pinned starting hashes; noob.json v2 gives exactly today's autonomy.json
    install_h3.py install     back up; new autonomyd.py, noob.py, init script; --check on noob.json;
                              retire autonomy.json and the dead events/ store (renamed, not deleted)
    install_h3.py restart     restart noobia-autonomyd only (not the agent)
    install_h3.py verify      hashes; the daemon runs on noob.json; autonomy.json gone; its view state moves
    install_h3.py rollback    restore the three files and the retired names, restart noobia-autonomyd
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(NOOBIA / "lynx/tools"))
sys.path.insert(0, str(NOOBIA / "common/autonomy"))
from lynx_wifi_v19_contact import ssh_command  # noqa: E402
import contacts  # noqa: E402

LIB = "/usr/local/lib/noobia/autonomy"
INITD = "/etc/init.d/noobia-autonomyd"
SUFFIX = ".bak-gwyn-h3"
RETIRED = ".retired-h3"
COMMON = NOOBIA / "common/autonomy"

# Lynx as of 2026-12-02 ~12:30 (LNX-H2 installed); preflight refuses anything else.
BEFORE = {
    f"{LIB}/autonomyd.py": "d07a04ddbbb8",
    f"{LIB}/noob.py": "f6a21eaeb3c2",
    INITD: "583b6514ee26",
    "/etc/noobia/autonomy.json": "26a250d96a9e",
    "/etc/noobia/noob.json": "d3d25de224e2",
}
FILES = [  # (source, target, mode)
    (COMMON / "autonomyd.py", f"{LIB}/autonomyd.py", "0600"),  # as on Lynx today (run via python3)
    (COMMON / "noob.py", f"{LIB}/noob.py", "0644"),
    (NOOBIA / "lynx/autonomy/noobia-autonomyd.initd", INITD, "0755"),
]
RETIRE = ["/etc/noobia/autonomy.json", "/var/lib/noobia/events"]  # nothing reads them after this step
PY = "cd /usr/local/lib/noobia && python3 -c"
SAME = ("import json; from autonomy.noob import Noob; "
        "a = Noob.load('/etc/noobia/noob.json').autonomy_config(); b = json.load(open('/etc/noobia/autonomy.json')); "
        "print('noob.json v2 gives autonomy.json:', 'SAME' if a == b else 'DIFFERENT ' + str(sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))))")


def remote(command: str, data: bytes | None = None, timeout: float = 90.0) -> str:
    argv = ssh_command(contacts.get("Lynx")["ip"], command)
    argv[-2:-2] = ["-p", "2222"]
    result = subprocess.run(argv, input=data, capture_output=True, timeout=timeout, check=False)
    out = result.stdout.decode(errors="replace")
    if result.returncode != 0:
        raise SystemExit(f"FAILED on Lynx (exit {result.returncode}): {command[:140]}\n{out}{result.stderr.decode(errors='replace')}")
    return out


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def remote_hashes(paths) -> dict:
    out = remote("sha256sum " + " ".join(paths) + " 2>/dev/null; true")
    return {line.split()[1]: line.split()[0] for line in out.splitlines() if len(line.split()) == 2}


def preflight() -> int:
    found = remote_hashes(BEFORE)
    ok = True
    for path, want in BEFORE.items():
        good = found.get(path, "").startswith(want)
        ok &= good
        print(f"{path}: {'ok' if good else 'DIFFERS ' + found.get(path, 'missing')[:12]}")
    same = remote(f"{PY} {json.dumps(SAME)}").strip()
    print(same)
    ok &= same.endswith("SAME")
    state = remote("rc-service noobia-autonomyd status | tail -1; "
                 "if ! command -v fuser >/dev/null; then echo 'events/ UNKNOWN (no fuser)'; "
                 "elif fuser /var/lib/noobia/events/events.db 2>/dev/null; then echo 'events/ IN USE'; else echo 'events/ unused'; fi").strip()
    print(state)
    ok &= state.endswith("events/ unused")
    print("preflight:", "PASS" if ok else "STOP: Lynx is not at the reviewed starting point")
    return 0 if ok else 1


def copy(source: Path, target: str, mode: str) -> None:
    remote(f"set -e; cat > {target}.new && chmod {mode} {target}.new && chown root:root {target}.new && mv {target}.new {target}",
           data=source.read_bytes())
    print(f"installed {target} ({mode})")


def install() -> int:
    if preflight() != 0:
        return 1
    remote(" && ".join(f"cp -p {source} {source}{SUFFIX}" for _, source, _ in FILES))
    print("backed up", ", ".join(t for _, t, _ in FILES), f"as *{SUFFIX}")
    for source, target, mode in FILES:
        copy(source, target, mode)
    print(remote(f"cd {LIB} && python3 autonomyd.py --config /etc/noobia/noob.json --check 2>&1 | tail -15").strip())
    remote(" && ".join(f"mv {p} {p}{RETIRED}" for p in RETIRE))
    print("retired (renamed):", ", ".join(f"{p}{RETIRED}" for p in RETIRE))
    print("install: done (not restarted; run restart, then verify)")
    return 0


def restart() -> int:
    print(remote("rc-service noobia-autonomyd restart 2>&1 | tail -2; sleep 4; rc-service noobia-autonomyd status | tail -1",
                 timeout=60).strip())
    return 0


def verify() -> int:
    want = {target: sha(source) for source, target, _ in FILES}
    found = remote_hashes(want)
    ok = True
    for path, digest in want.items():
        good = found.get(path) == digest
        ok &= good
        print(f"{path}: {'ok' if good else 'MISMATCH'}")
    out = remote("rc-service noobia-autonomyd status | tail -1; ps -o args | grep '[a]utonomyd.py' | head -1; "
                 "for p in " + " ".join(RETIRE) + "; do test -e $p && echo \"STILL THERE $p\" || echo \"retired $p\"; done; "
                 "a=$(stat -c %Y /var/lib/noobia/autonomy/view-state.json); sleep 20; "
                 "b=$(stat -c %Y /var/lib/noobia/autonomy/view-state.json); "
                 "[ $b -gt $a ] && echo 'view state moving' || echo 'view state STILL'").strip()
    print(out)
    ok &= "started" in out and "--config /etc/noobia/noob.json" in out and "STILL" not in out
    print("verify:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def rollback() -> int:
    restore = " ; ".join(f"if [ -f {t}{SUFFIX} ]; then cp -p {t}{SUFFIX} {t} && echo 'restored {t}'; "
                         f"else echo 'NO BACKUP for {t}: left as is'; fi" for _, t, _ in FILES)
    print(remote(restore).strip())
    print(remote(" ; ".join(f"if [ -e {p}{RETIRED} ] && [ ! -e {p} ]; then mv {p}{RETIRED} {p} && echo 'put back {p}'; fi"
                            for p in RETIRE) + "; true").strip())
    return restart()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("step", choices=("preflight", "install", "restart", "verify", "rollback"))
    return {"preflight": preflight, "install": install, "restart": restart, "verify": verify,
            "rollback": rollback}[ap.parse_args().step]()


if __name__ == "__main__":
    sys.exit(main())
