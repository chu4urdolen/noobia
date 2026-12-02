#!/usr/bin/env python3
"""Packet LNX-H2: Lynx on the one config (noob.json v2) and the one memory database.

Run from Nexus (/noobia). Bounded, printed, nothing reboots. See
INSTALL-PACKET-LNX-H2-ONE-CONFIG.md and common/autonomy/HARNESS.md.

    install_h2.py preflight   read-only: pinned starting hashes, her memory files, the worker
    install_h2.py install     modules + contact book, memory.db import, lynx-note switch,
                              catch-up import, noob.json v2 (old kept as noob.json.v1)
    install_h2.py verify      hashes, the loader on Lynx, memory.db matches notes.db, a search
    install_h2.py restart     restart lynx-agent-worker (memory boot on memory.db)
    install_h2.py rollback    copy notes written since back to notes.db, restore v1, restart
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
MEMORY = "/var/lib/noobia/memory"
SUFFIX = ".bak-gwyn-h2"
COMMON = NOOBIA / "common/autonomy"

# Lynx as of 2026-12-02 ~11:00 (LNX-LS1 + Update 1 installed); preflight refuses anything else.
BEFORE = {
    "/usr/local/bin/lynx-note": "43a05e591e9beec2596e8075476d2dffc0f03ed3d54df07fad9de23d51a27a55",
    "/etc/noobia/noob.json": "5ce19ff51e7121d9c3203986d51109a4642c4a8491127ebd30b1f86a4d1202c8",
    f"{LIB}/memory/boot.py": "7a50bfeba95bdc55ad65d37acd4e19ab946df1e8161988bcd2f005816a2ea29f",
    f"{LIB}/memory/consolidate.py": "b5bed8a82a4f1ed9b8fda3fc6e273d669712e4e195345b66023e92f51db1c0fc",
}
FILES = [  # (source, target, mode)
    (COMMON / "noob.py", f"{LIB}/noob.py", "0644"),
    (COMMON / "contacts.py", f"{LIB}/contacts.py", "0644"),
    (NOOBIA / "common/CONTACT-BOOK.md", f"{LIB}/CONTACT-BOOK.md", "0644"),
    (COMMON / "memory/store.py", f"{LIB}/memory/store.py", "0644"),
    (COMMON / "memory/note_tool.py", f"{LIB}/memory/note_tool.py", "0644"),
    (COMMON / "memory/consolidate.py", f"{LIB}/memory/consolidate.py", "0644"),
    (COMMON / "memory/boot.py", f"{LIB}/memory/boot.py", "0644"),
    (NOOBIA / "lynx/tools/memory/lynx-note", "/usr/local/bin/lynx-note", "0755"),
]
PY = f"cd /usr/local/lib/noobia && python3 -c"
IMPORT = ("from autonomy.memory.store import MemoryStore; s = MemoryStore('{m}/memory.db'); "
          "print('import', s.import_legacy('{m}', '/var/lib/lynx-agent/memory/conversation.json'))").format(m=MEMORY)


def lynx_ip() -> str:
    return contacts.get("Lynx")["ip"]


def remote(command: str, data: bytes | None = None, timeout: float = 90.0) -> str:
    argv = ssh_command(lynx_ip(), command)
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
        good = found.get(path) == want
        ok &= good
        print(f"{path}: {'ok' if good else 'DIFFERS ' + found.get(path, 'missing')[:12]}")
    print(remote(f"ls {MEMORY}; test -e {MEMORY}/memory.db && echo 'memory.db ALREADY EXISTS' || echo 'no memory.db yet'; "
                 "rc-service lynx-agent-worker status | tail -1").strip())
    print("preflight:", "PASS" if ok else "STOP: Lynx is not at the reviewed starting point")
    return 0 if ok else 1


def copy(source: Path, target: str, mode: str) -> None:
    remote(f"set -e; cat > {target}.new && chmod {mode} {target}.new && chown root:root {target}.new && mv {target}.new {target}",
           data=source.read_bytes())
    print(f"installed {target} ({mode})")


def install() -> int:
    if preflight() != 0:
        return 1
    remote("start-stop-daemon --stop --quiet --pidfile /run/lynx/memory-boot.pid --retry TERM/5/KILL/2 2>/dev/null; true")
    print("memory boot stopped for the move (the worker restart starts it again)")
    remote(" && ".join(f"cp -p {p} {p}{SUFFIX}" for p in BEFORE))
    print("backed up", ", ".join(BEFORE), f"as *{SUFFIX}")
    for source, target, mode in FILES:
        if target != "/usr/local/bin/lynx-note":
            copy(source, target, mode)
    print(remote(f"{PY} {json.dumps(IMPORT)}").strip())               # 1: her older files into memory.db
    copy(*next(f for f in FILES if f[1] == "/usr/local/bin/lynx-note"))  # 2: notes now go to memory.db
    print(remote(f"{PY} {json.dumps(IMPORT)}").strip(), "(catch-up)")  # 3: anything written in between
    print(remote(f"cd /usr/local/lib/noobia && python3 -m autonomy.noob --write-v2 /etc/noobia/noob.json").strip())
    print("install: done (not restarted; run verify, then restart)")
    return 0


def verify() -> int:
    want = {target: sha(source) for source, target, _ in FILES}
    found = remote_hashes(want)
    ok = True
    for path, digest in want.items():
        good = found.get(path) == digest
        ok &= good
        print(f"{path}: {'ok' if good else 'MISMATCH'}")
    check = ("import json, sqlite3; from autonomy.noob import Noob; from autonomy.memory.store import MemoryStore; "
             "n = Noob.load(); d = n.describe(); print('config', d['source'], 'version', n.config['version']); "
             "print('memory_db', d['memory_db']); print('brain', [b['base_url'] for b in d['brain']]); "
             "print('aigel', d['services'].get('aigel')); "
             f"old = sqlite3.connect('file:{MEMORY}/notes.db?mode=ro', uri=True).execute('select count(*) from notes').fetchone()[0]; "
             "s = MemoryStore(n.memory_db, readonly=True); new = len(s.notes()); "
             "print('notes old', old, 'new', new, 'OK' if new >= old else 'MISSING'); "
             "print('life story', (s.life_story() or {}).get('last_checkpoint_day')); "
             "print('search', len(s.search('Banshee')), 'hits')")
    out = remote(f"{PY} {json.dumps(check)}").strip()
    print(out)
    nexus = contacts.get("Nexus")["ip"]  # from the contact book, never a literal
    ok &= "version 2" in out and "notes old" in out and "MISSING" not in out and f"{nexus}:8080" in out
    print("verify:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def restart() -> int:
    print(remote("rc-service lynx-agent-worker restart 2>&1 | tail -2; sleep 3; "
                 "cat /run/lynx/memory-boot.pid >/dev/null 2>&1 && echo 'memory boot running'; "
                 "rc-service lynx-agent-worker status | tail -1", timeout=120).strip())
    return 0


def rollback() -> int:
    back = ("import sqlite3; m = sqlite3.connect('{m}/memory.db'); o = sqlite3.connect('{m}/notes.db'); "
            "rows = m.execute('select id, ts, text, tags, processed from notes').fetchall(); "
            "n = sum(o.execute('insert or ignore into notes (id, ts, text, tags, processed) values (?,?,?,?,?)', r).rowcount for r in rows); "
            "o.commit(); print('copied', n, 'notes back to notes.db')").format(m=MEMORY)
    print(remote(f"test -e {MEMORY}/memory.db && python3 -c {json.dumps(back)} || echo 'no memory.db'").strip())
    restore = " ; ".join(f"if [ -f {p}{SUFFIX} ]; then cp -p {p}{SUFFIX} {p} && echo 'restored {p}'; "
                         f"else echo 'NO BACKUP for {p}: left as is'; fi" for p in BEFORE)
    print(remote(restore).strip())
    print("memory.db and the new modules stay (harmless, unused by the v1 setup)")
    return restart()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("step", choices=("preflight", "install", "verify", "restart", "rollback"))
    return {"preflight": preflight, "install": install, "verify": verify, "restart": restart,
            "rollback": rollback}[ap.parse_args().step]()


if __name__ == "__main__":
    sys.exit(main())
