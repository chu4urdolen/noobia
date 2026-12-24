#!/usr/bin/env python3
"""noobia-config-snapshot: versioned copies of a Noob machine's live configuration, kept on Nexus.

Linux-generic (PLACEMENT.md C13), from Lynx's lynx-config-snapshot (NA-70). Each machine is one
JSON profile in this folder's profiles/ (or --profile PATH): which named folders, files, globs and
SQLite databases to copy, its init system (openrc or systemd), how to reach it (ssh alias), where
the copies live, and which files a restore cannot do without.

  snapshot  pull the named config; keep it only if something changed
  diff      what changed on the machine since the last kept snapshot (hashes only)
  drill     restore the latest snapshot into a throwaway folder and verify it
  list      the kept snapshots

Snapshots may hold secrets, so they live in a private, Git-ignored store (mode 700, files 600).
File contents are never printed. On the machine it only reads the named paths (no recursive
search; folders are read one level deep) and writes one temp copy per SQLite DB, removed at once.
Output: one JSON object.
"""
from __future__ import annotations

import argparse
import base64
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
PROFILES = Path(__file__).resolve().parent / "profiles"
KEEP = 200
SSH_TIMEOUT = 60

# Runs on the machine (python3 from stdin, the profile as one base64 argument).
REMOTE = r'''
import base64, glob, hashlib, io, json, os, sqlite3, subprocess, sys, tarfile
P = json.loads(base64.b64decode(sys.argv[1]))
if P.get("hostname") and os.uname().nodename != P["hostname"]:
    sys.exit("unexpected snapshot host")
paths = []
for d in P.get("dirs", []):
    if os.path.isdir(d):
        paths += [os.path.join(d, n) for n in sorted(os.listdir(d)) if os.path.isfile(os.path.join(d, n))]
paths += [f for f in P.get("files", []) if os.path.isfile(f)]
for g in P.get("globs", []):
    paths += sorted(p for p in glob.glob(g) if os.path.isfile(p))
entries = {}
for p in sorted(set(paths)):
    try:
        if P.get("regular_only") and os.path.realpath(p) != p:
            sys.exit("linked path in pinned profile")
        with open(p, "rb") as fh:
            entries[p.lstrip("/")] = fh.read()
    except OSError:
        pass                                   # unreadable for this login: left out, listed below
for i, db in enumerate(P.get("sqlite", [])):
    if not os.path.isfile(db):
        continue
    tmp = os.path.join(P.get("tmp", "/tmp"), "cfgsnap-%d-%d.db" % (os.getpid(), i))
    try:
        src = sqlite3.connect("file:%s?mode=ro" % db, uri=True, timeout=5)
        dst = sqlite3.connect(tmp)
        src.backup(dst); dst.close(); src.close()
        with open(tmp, "rb") as fh:
            entries[db.lstrip("/")] = fh.read()
    finally:
        try: os.unlink(tmp)
        except OSError: pass
init = P.get("init")
if init == "openrc":
    lv = {}
    for lvl in ("boot", "default", "sysinit"):
        d = "/etc/runlevels/" + lvl
        if os.path.isdir(d):
            lv[lvl] = sorted(os.listdir(d))
    entries["RUNLEVELS.json"] = json.dumps(lv, indent=1, sort_keys=True).encode()
elif init == "systemd":
    out = subprocess.run(["systemctl", "list-unit-files", "--state=enabled", "--no-legend", "--no-pager"],
                         capture_output=True, text=True, timeout=20).stdout
    units = sorted(line.split()[0] for line in out.splitlines() if line.strip())
    entries["ENABLED-UNITS.json"] = json.dumps(units, indent=1).encode()
manifest = {name: hashlib.sha256(data).hexdigest() for name, data in entries.items()}
modes = {}
for name in entries:
    try: modes[name] = oct(os.stat("/" + name).st_mode & 0o7777)
    except OSError: pass
unreadable = sorted(p for p in set(paths) if p.lstrip("/") not in entries)
if sys.argv[2:] == ["manifest"]:
    sys.stdout.write(json.dumps(manifest)); sys.exit(0)
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as tar:
    for name, data in sorted(entries.items()):
        info = tarfile.TarInfo(name); info.size = len(data); info.mode = 0o600
        tar.addfile(info, io.BytesIO(data))
    blob = json.dumps({"files": manifest, "modes": modes, "unreadable": unreadable}, indent=1, sort_keys=True).encode()
    info = tarfile.TarInfo("MANIFEST.json"); info.size = len(blob); info.mode = 0o600
    tar.addfile(info, io.BytesIO(blob))
sys.stdout.buffer.write(buf.getvalue())
'''


def load_profile(name_or_path: str) -> dict:
    p = Path(name_or_path)
    if not p.is_file():
        p = PROFILES / f"{name_or_path}.json"
    prof = json.loads(p.read_text(encoding="utf-8"))
    for key in ("name", "ssh", "store"):
        if not prof.get(key):
            raise ValueError(f"profile {p} has no {key!r}")
    return prof


class Snapshots:
    def __init__(self, profile: dict, remote_fn=None):
        self.p = profile
        store = Path(os.path.expandvars(profile["store"]))
        self.store = store if store.is_absolute() else NOOBIA / store
        self.remote_fn = remote_fn or self._ssh

    def _ssh(self, mode: str) -> bytes:
        arg = base64.b64encode(json.dumps(self.p).encode()).decode()
        cmd = f"python3 - {arg}" + (" manifest" if mode == "manifest" else "")
        argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]
        argv += [str(o) for o in self.p.get("ssh_options", [])]     # e.g. a pinned host key
        if self.p.get("port"):
            argv += ["-p", str(self.p["port"])]
        argv += [self.p["ssh"], cmd]
        r = subprocess.run(argv, input=REMOTE.encode(), capture_output=True, timeout=SSH_TIMEOUT)
        if r.returncode != 0:
            raise RuntimeError(f"{self.p['name']} read failed (exit {r.returncode}): "
                               f"{r.stderr.decode(errors='replace').strip()[-200:]}")
        return r.stdout

    @staticmethod
    def digest(files: dict) -> str:
        return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()

    def kept(self) -> list[Path]:
        return sorted(self.store.glob("*.tar.gz")) if self.store.is_dir() else []

    @staticmethod
    def manifest_of(tar_path: Path) -> dict:
        with tarfile.open(tar_path, "r:gz") as tar:
            return json.load(tar.extractfile("MANIFEST.json"))

    @staticmethod
    def compare(old: dict, new: dict) -> dict:
        return {"added": sorted(set(new) - set(old)), "removed": sorted(set(old) - set(new)),
                "changed": sorted(k for k in set(old) & set(new) if old[k] != new[k])}

    def snapshot(self, force: bool = False) -> dict:
        blob = self.remote_fn("tar")
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
            man = json.load(tar.extractfile("MANIFEST.json"))
        files, d = man["files"], self.digest(man["files"])
        if self.p.get("require_complete") and any(
                e.lstrip("/") not in files for e in self.p.get("essentials", [])):
            raise RuntimeError("incomplete configuration on pinned host")
        prev = self.kept()
        if prev and self.digest(self.manifest_of(prev[-1])["files"]) == d and not force:
            return {"ok": True, "result": "unchanged", "latest": prev[-1].name, "files": len(files)}
        self.store.mkdir(parents=True, exist_ok=True)
        os.chmod(self.store, 0o700)
        name = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"-{d[:10]}.tar.gz"
        out = self.store / name
        tmp = out.with_suffix(".part")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(blob)
        os.replace(tmp, out)
        changes = self.compare(self.manifest_of(prev[-1])["files"], files) if prev else None
        pruned = []
        for old in self.kept()[:-int(self.p.get("keep", KEEP))]:
            old.unlink()
            pruned.append(old.name)
        return {"ok": True, "result": "kept", "snapshot": name, "files": len(files), "bytes": len(blob),
                "unreadable": man.get("unreadable", []), "changes_since_previous": changes, "pruned": pruned}

    def diff(self) -> dict:
        prev = self.kept()
        if not prev:
            return {"ok": False, "error": "no snapshot yet; run: noobia-config-snapshot NAME snapshot"}
        now = json.loads(self.remote_fn("manifest"))
        ch = self.compare(self.manifest_of(prev[-1])["files"], now)
        return {"ok": True, "since": prev[-1].name, "unchanged": not any(ch.values()), **ch}

    def drill(self) -> dict:
        prev = self.kept()
        if not prev:
            return {"ok": False, "error": "no snapshot yet"}
        snap, problems, tables = prev[-1], [], {}
        work = Path(tempfile.mkdtemp(prefix=".drill-", dir=self.store))
        try:
            os.chmod(work, 0o700)
            with tarfile.open(snap, "r:gz") as tar:
                tar.extractall(work, filter="data")
            man = json.loads((work / "MANIFEST.json").read_text())["files"]
            for name, h in man.items():
                f = work / name
                if not f.is_file():
                    problems.append(f"missing {name}")
                elif hashlib.sha256(f.read_bytes()).hexdigest() != h:
                    problems.append(f"hash mismatch {name}")
                elif name.endswith(".json"):
                    try:
                        json.loads(f.read_text())
                    except ValueError:
                        problems.append(f"bad JSON {name}")
            for db in self.p.get("sqlite", []):
                f = work / db.lstrip("/")
                if f.is_file():
                    con = sqlite3.connect(f)
                    ok = con.execute("PRAGMA integrity_check").fetchone()[0]
                    tables[db] = con.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
                    con.close()
                    if ok != "ok":
                        problems.append(f"{db} integrity: {ok}")
            problems += [f"essential missing {e}" for e in self.p.get("essentials", []) if e.lstrip("/") not in man]
            return {"ok": not problems, "snapshot": snap.name, "files_verified": len(man), "sqlite_tables": tables,
                    "problems": problems,
                    "restore_hint": self.p.get("restore_hint",
                        "on the machine: tar -xzf SNAPSHOT -C / <paths>, then restart the touched service")}
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def listing(self) -> dict:
        return {"ok": True, "store": str(self.store),
                "snapshots": [{"name": p.name, "bytes": p.stat().st_size} for p in self.kept()]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("profile", help="a profile name in profiles/ (e.g. argus) or a path to one")
    ap.add_argument("action", choices=["snapshot", "diff", "drill", "list"])
    ap.add_argument("--force", action="store_true", help="keep a snapshot even if unchanged")
    a = ap.parse_args(argv)
    try:
        s = Snapshots(load_profile(a.profile))
        res = {"snapshot": lambda: s.snapshot(a.force), "diff": s.diff, "drill": s.drill, "list": s.listing}[a.action]()
    except (RuntimeError, subprocess.TimeoutExpired, OSError, tarfile.TarError, ValueError) as exc:
        res = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
    print(json.dumps(res, indent=1))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
