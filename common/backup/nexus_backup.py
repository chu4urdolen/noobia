#!/usr/bin/env python3
"""nexus-backup: an encrypted copy of what only Nexus has, kept on Argus's Pi (restic over SSH).

    nexus-backup run       back up the private data now, prove it restores, drop old snapshots (nightly)
    nexus-backup run-if-due  the same, but only when the last good copy is older than 20 hours (hourly timer)
    nexus-backup run-lynx  back up lynx/backups (large: by hand, best over a cable); unchanged files are not sent again
    nexus-backup status    the last good backup and its age (exit 1 when older than 3 days)
    nexus-backup list      the snapshots on the Pi
    nexus-backup init      create the key (once) and the empty repository

In the nightly one: every */private folder, forge memory, and Forge talk. Not in either: code (GitHub has it),
models and runtimes (they can be rebuilt), dushich/private/tmp. Live SQLite databases are copied with SQLite's
backup API first, so a snapshot never holds a half-written database.

The key is common/private/nexus-backup.key. Without it nobody can read the backup, so a second copy is
on Argus's Pi (see README.md beside this file).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
REPO = os.environ.get("NEXUS_BACKUP_REPO", "sftp:argus:/noobia/argus/nexus-backup")
PRIVATE = Path(os.environ.get("NEXUS_BACKUP_PRIVATE", NOOBIA / "common/private"))
KEY = PRIVATE / "nexus-backup.key"
STATE = PRIVATE / "nexus-backup-state.json"
FORGE_DB = NOOBIA / "dushich/workspace/forge.db"
TALK_DB = Path(os.environ.get("NEXUS_BACKUP_TALK_DB", Path.home() / ".local/state/noobia/forge-talk.db"))
SKIP = [NOOBIA / "dushich/private/tmp"]
KEEP = ["--keep-daily", "7", "--keep-weekly", "5", "--keep-monthly", "6"]
KEEP_LYNX = ["--keep-last", "3"]
LYNX = NOOBIA / "lynx/backups"
STALE_S = 3 * 86400
DUE_S = 20 * 3600
OFFLINE = ("no route to host", "connection timed out", "connection refused", "could not resolve", "host is down",
           "network is unreachable")


class BackupError(Exception):
    pass


def restic(*args: str, timeout: int = 7200) -> str:
    env = dict(os.environ, RESTIC_REPOSITORY=REPO, RESTIC_PASSWORD_FILE=str(KEY))
    try:
        done = subprocess.run(["restic", *args], env=env, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise BackupError(f"restic {args[0]}: {type(exc).__name__}") from exc
    if done.returncode != 0:
        raise BackupError(f"restic {args[0]} exit {done.returncode}: {done.stderr.strip()[-400:]}")
    return done.stdout


def sources() -> list[Path]:
    return [p for p in sorted(NOOBIA.glob("*/private")) if p.is_dir() and not p.is_symlink() and not p.parent.is_symlink()]


def is_sqlite(path: Path) -> bool:
    try:
        with path.open("rb") as file:
            return file.read(16) == b"SQLite format 3\0"
    except OSError:
        return False


def live_databases(roots: list[Path]) -> list[Path]:
    """Databases that may be open now."""
    found = [p for p in (FORGE_DB, TALK_DB) if p.is_file()]
    for root in roots:
        for folder, names, files in os.walk(root):
            names[:] = [n for n in names if Path(folder, n) not in SKIP and Path(folder, n) != PRIVATE / "staging"]
            found += [p for p in (Path(folder, f) for f in files) if not p.is_symlink() and p.is_file() and is_sqlite(p)]
    return found


def snapshot_databases(databases: list[Path], staging: Path) -> tuple[list[Path], list[str]]:
    copied, problems = [], []
    for path in databases:
        target = staging / str(path).lstrip("/")
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            live, copy = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=20), sqlite3.connect(target)
            try:
                live.backup(copy)
            finally:
                live.close()
                copy.close()
            copied.append(path)
        except sqlite3.Error as exc:
            target.unlink(missing_ok=True)
            problems.append(f"{path}: {exc}; taken as a plain file")
    return copied, problems


def prove_restore(staging: Path) -> str:
    """Read forge memory back out of the new snapshot and check it."""
    with tempfile.TemporaryDirectory(dir=PRIVATE) as folder:
        restic("restore", "latest", "--tag", "nexus", "--target", folder, "--include", str(staging / str(FORGE_DB).lstrip("/")))
        back = next(Path(folder).rglob(FORGE_DB.name), None)
        if back is None:
            raise BackupError("the new snapshot has no forge.db")
        db = sqlite3.connect(back)
        try:
            check = db.execute("PRAGMA quick_check").fetchone()[0]
            notes = db.execute("SELECT count(*) FROM project_notes").fetchone()[0]
        except sqlite3.Error as exc:
            raise BackupError(f"restored forge.db cannot be read: {exc}") from exc
        finally:
            db.close()
        if check != "ok":
            raise BackupError(f"restored forge.db: {check}")
        return f"forge.db restored and intact, {notes} notes"


def run() -> dict:
    started = time.time()
    if not KEY.is_file():
        raise BackupError("no key yet: run nexus-backup init")
    restic("unlock", timeout=120)  # removes only stale locks, for example after a power cut
    staging = PRIVATE / "staging"  # a fixed path, so restic recognises unchanged files
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(mode=0o700)
    try:
        roots = sources()
        copied, problems = snapshot_databases(live_databases(roots), staging)
        skip = [str(p) for p in SKIP]
        for path in copied:
            skip += [str(path), f"{path}-wal", f"{path}-shm"]
        (staging / "exclude.txt").write_text("\n".join(skip) + "\n", encoding="utf-8")
        out = restic("backup", "--json", "--quiet", "--tag", "nexus", "--exclude-file", str(staging / "exclude.txt"),
                     *map(str, roots), *([] if PRIVATE in roots else [str(staging)]))
        summary = json.loads(out.strip().splitlines()[-1])
        proof = prove_restore(staging)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    restic("forget", "--tag", "nexus", "--group-by", "tags", *KEEP, "--prune", "--quiet")
    restic("check", "--quiet")
    result = {"ok": True, "time": time.time(), "snapshot": summary["snapshot_id"][:8], "files": summary["total_files_processed"],
              "size_mb": round(summary["total_bytes_processed"] / 1e6), "sent_mb": round(summary["data_added"] / 1e6, 1),
              "databases": len(copied), "proof": proof, "problems": problems, "seconds": round(time.time() - started)}
    STATE.write_text(json.dumps(result), encoding="utf-8")
    return result


def run_lynx() -> dict:
    """Finished backup files, so no database copies. The proof is that restic reads every byte back and checks it."""
    started = time.time()
    if not KEY.is_file():
        raise BackupError("no key yet: run nexus-backup init")
    restic("unlock", timeout=120)
    out = restic("backup", "--json", "--quiet", "--tag", "lynx", str(LYNX), timeout=12 * 3600)
    summary = json.loads(out.strip().splitlines()[-1])
    restic("forget", "--tag", "lynx", "--group-by", "tags", *KEEP_LYNX, "--prune", "--quiet")
    restic("check", "--read-data", "--quiet", timeout=12 * 3600)
    return {"ok": True, "snapshot": summary["snapshot_id"][:8], "files": summary["total_files_processed"],
            "size_mb": round(summary["total_bytes_processed"] / 1e6), "sent_mb": round(summary["data_added"] / 1e6, 1),
            "proof": "every byte read back and checked", "seconds": round(time.time() - started)}


def status() -> dict:
    try:
        last = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"ok": False, "error": "no good backup yet"}
    age = time.time() - last["time"]
    return {**last, "ok": age < STALE_S, "age_hours": round(age / 3600, 1)}


def run_if_due() -> dict:
    """The timer asks every hour, so a Wi-Fi drop or a switched-off Pi costs an hour, not a day."""
    last = status()
    if "time" in last and time.time() - last["time"] < DUE_S:
        return {"ok": True, "skipped": "not due yet", "last_good_hours": last["age_hours"]}
    return run()


def init() -> dict:
    PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not KEY.exists():
        with os.fdopen(os.open(KEY, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
            file.write(secrets.token_urlsafe(32) + "\n")
    restic("init", timeout=120)
    return {"ok": True, "repository": REPO, "key": f"{KEY} (put a second copy outside Nexus, see common/backup/README.md)"}


def main() -> int:
    os.umask(0o077)
    command = sys.argv[1] if len(sys.argv) == 2 else ""
    try:
        if command == "list":
            print(restic("snapshots", "--compact", timeout=300))
            return 0
        if command not in ("run", "run-if-due", "run-lynx", "status", "init"):
            print(__doc__)
            return 2
        result = {"run": run, "run-if-due": run_if_due, "run-lynx": run_lynx, "status": status, "init": init}[command]()
    except BackupError as exc:
        result = {"ok": False, "error": str(exc)}
        if command in ("run", "run-if-due") and any(text in str(exc).lower() for text in OFFLINE):
            last = status()
            # The Pi may be off for a night. That only counts as a failure when the last good copy is getting old.
            result = {"ok": last["ok"], "skipped": "Argus's Pi is not reachable", "last_good_hours": last.get("age_hours")}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
