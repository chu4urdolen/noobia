#!/usr/bin/env python3
"""lynx-config-snapshot: versioned copies of Lynx's live configuration on Nexus (NA-70).

  snapshot  pull her config from the phone; keep it only if something changed
  diff      what changed on the phone since the last kept snapshot (hashes only)
  drill     restore the latest snapshot into a throwaway folder and verify it
  list      the kept snapshots

Snapshots hold secrets (Wi-Fi, WireGuard and inference keys), so they live in the
private, Git-ignored lynx/backups/config-snapshots (mode 700, files 600), which
`nexus-backup run-lynx` copies encrypted. File contents are never printed.
On the phone it only reads named paths (no recursive search) and writes one temp
copy of the reflex DB under /run/lynx, removed at once. Output: one JSON object.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
STORE = Path(os.environ.get("LYNX_CONFIG_STORE", NOOBIA / "lynx/backups/config-snapshots"))
KEEP = 200  # ~110 KB each; patterns.json hit counters change often
SSH_TIMEOUT = 60

# Runs on Lynx (python3 from stdin). Prints a gzip tar to stdout, or with "manifest" only the manifest.
REMOTE = r'''
import glob, hashlib, io, json, os, sqlite3, sys, tarfile
DIRS = ["/etc/noobia", "/etc/lynx", "/etc/lynx/wireguard", "/var/lib/noobia/reflex/scripts"]
FILES = ["/var/lib/noobia/autonomy/patterns.json", "/var/lib/noobia/autonomy/event_priorities.json",
         "/var/lib/noobia/autonomy/priority_map.json", "/etc/conf.d/lynx-wifi"]
GLOBS = ["/var/lib/noobia/tools/*.py", "/etc/init.d/lynx-*", "/etc/init.d/noobia-*"]
DB = "/var/lib/noobia/reflex/reflexes.db"
paths = []
for d in DIRS:
    if os.path.isdir(d):
        paths += [os.path.join(d, n) for n in sorted(os.listdir(d)) if os.path.isfile(os.path.join(d, n))]
paths += [f for f in FILES if os.path.isfile(f)]
for g in GLOBS:
    paths += sorted(p for p in glob.glob(g) if os.path.isfile(p))
entries = {}
for p in sorted(set(paths)):
    with open(p, "rb") as fh:
        entries[p.lstrip("/")] = fh.read()
if os.path.isfile(DB):
    tmp = "/run/lynx/cfgsnap-reflexes.db"
    try:
        src = sqlite3.connect("file:%s?mode=ro" % DB, uri=True, timeout=5)
        dst = sqlite3.connect(tmp)
        src.backup(dst); dst.close(); src.close()
        with open(tmp, "rb") as fh:
            entries[DB.lstrip("/")] = fh.read()
    finally:
        try: os.unlink(tmp)
        except OSError: pass
runlevels = {}
for lvl in ("boot", "default", "sysinit"):
    d = "/etc/runlevels/" + lvl
    if os.path.isdir(d):
        runlevels[lvl] = sorted(os.listdir(d))
entries["RUNLEVELS.json"] = json.dumps(runlevels, indent=1, sort_keys=True).encode()
manifest = {name: hashlib.sha256(data).hexdigest() for name, data in entries.items()}
modes = {}
for name in entries:
    try: modes[name] = oct(os.stat("/" + name).st_mode & 0o7777)
    except OSError: pass
if sys.argv[1:] == ["manifest"]:
    sys.stdout.write(json.dumps(manifest)); sys.exit(0)
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as tar:
    for name, data in sorted(entries.items()):
        info = tarfile.TarInfo(name); info.size = len(data); info.mode = 0o600
        tar.addfile(info, io.BytesIO(data))
    blob = json.dumps({"files": manifest, "modes": modes}, indent=1, sort_keys=True).encode()
    info = tarfile.TarInfo("MANIFEST.json"); info.size = len(blob); info.mode = 0o600
    tar.addfile(info, io.BytesIO(blob))
sys.stdout.buffer.write(buf.getvalue())
'''


def ssh_argv(command: str, ip: str, port: str) -> list[str]:
    sys.path.insert(0, str(NOOBIA / "lynx/tools"))
    from lynx_wifi_v19_contact import ssh_command  # pinned key + known_hosts
    argv = ssh_command(ip, command)
    argv[-2:-2] = ["-p", port]
    return argv


def remote(mode: str, ip: str, port: str) -> bytes:
    cmd = "python3 - manifest" if mode == "manifest" else "python3 -"
    r = subprocess.run(ssh_argv(cmd, ip, port), input=REMOTE.encode(), capture_output=True, timeout=SSH_TIMEOUT)
    if r.returncode != 0:
        raise RuntimeError(f"phone read failed (exit {r.returncode}): {r.stderr.decode(errors='replace').strip()[-200:]}")
    return r.stdout


def digest(files: dict) -> str:
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def kept() -> list[Path]:
    return sorted(STORE.glob("*.tar.gz")) if STORE.is_dir() else []


def manifest_of(tar_path: Path) -> dict:
    with tarfile.open(tar_path, "r:gz") as tar:
        return json.load(tar.extractfile("MANIFEST.json"))


def compare(old: dict, new: dict) -> dict:
    return {"added": sorted(set(new) - set(old)), "removed": sorted(set(old) - set(new)),
            "changed": sorted(k for k in set(old) & set(new) if old[k] != new[k])}


def cmd_snapshot(a) -> dict:
    blob = remote("tar", a.ip, a.port)
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        files = json.load(tar.extractfile("MANIFEST.json"))["files"]
    d = digest(files)
    prev = kept()
    if prev and digest(manifest_of(prev[-1])["files"]) == d and not a.force:
        return {"ok": True, "result": "unchanged", "latest": prev[-1].name, "files": len(files)}
    STORE.mkdir(parents=True, exist_ok=True)
    os.chmod(STORE, 0o700)
    name = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"-{d[:10]}.tar.gz"
    out = STORE / name
    tmp = out.with_suffix(".part")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(blob)
    os.replace(tmp, out)
    changes = compare(manifest_of(prev[-1])["files"], files) if prev else None
    removed = []
    for old in kept()[:-KEEP]:
        old.unlink()
        removed.append(old.name)
    return {"ok": True, "result": "kept", "snapshot": name, "files": len(files), "bytes": len(blob),
            "changes_since_previous": changes, "pruned": removed}


def cmd_diff(a) -> dict:
    prev = kept()
    if not prev:
        return {"ok": False, "error": "no snapshot yet; run: lynx-config-snapshot snapshot"}
    now = json.loads(remote("manifest", a.ip, a.port))
    ch = compare(manifest_of(prev[-1])["files"], now)
    return {"ok": True, "since": prev[-1].name, "unchanged": not any(ch.values()), **ch}


def cmd_drill(a) -> dict:
    prev = kept()
    if not prev:
        return {"ok": False, "error": "no snapshot yet"}
    snap = prev[-1]
    problems = []
    work = Path(tempfile.mkdtemp(prefix=".drill-", dir=STORE))
    try:
        os.chmod(work, 0o700)
        with tarfile.open(snap, "r:gz") as tar:
            tar.extractall(work, filter="data")
        man = json.loads((work / "MANIFEST.json").read_text())["files"]
        for name, h in man.items():
            p = work / name
            if not p.is_file():
                problems.append(f"missing {name}")
            elif hashlib.sha256(p.read_bytes()).hexdigest() != h:
                problems.append(f"hash mismatch {name}")
            elif name.endswith(".json"):
                try:
                    json.loads(p.read_text())
                except ValueError:
                    problems.append(f"bad JSON {name}")
        db = work / "var/lib/noobia/reflex/reflexes.db"
        if db.is_file():
            con = sqlite3.connect(db)
            ok = con.execute("PRAGMA integrity_check").fetchone()[0]
            rules = con.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
            con.close()
            if ok != "ok":
                problems.append(f"reflex DB integrity: {ok}")
        else:
            rules = 0
        essentials = ["etc/noobia/noob.json", "etc/lynx/wpa_supplicant.conf", "var/lib/noobia/autonomy/patterns.json"]
        problems += [f"essential missing {e}" for e in essentials if e not in man]
        return {"ok": not problems, "snapshot": snap.name, "files_verified": len(man),
                "reflex_db_tables": rules, "problems": problems,
                "restore_hint": "on the phone: tar -xzf SNAPSHOT -C / <paths>, then restart the touched service"}
    finally:
        shutil.rmtree(work, ignore_errors=True)


def cmd_list(a) -> dict:
    return {"ok": True, "store": str(STORE),
            "snapshots": [{"name": p.name, "bytes": p.stat().st_size} for p in kept()]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=["snapshot", "diff", "drill", "list"])
    ap.add_argument("--ip", default="192.168.100.107")
    ap.add_argument("--port", default="2222")
    ap.add_argument("--force", action="store_true", help="keep a snapshot even if unchanged")
    a = ap.parse_args()
    try:
        res = {"snapshot": cmd_snapshot, "diff": cmd_diff, "drill": cmd_drill, "list": cmd_list}[a.action](a)
    except (RuntimeError, subprocess.TimeoutExpired, OSError, tarfile.TarError, ValueError) as exc:
        res = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
    print(json.dumps(res, indent=1))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
