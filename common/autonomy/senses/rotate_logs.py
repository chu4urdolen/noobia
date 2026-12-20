#!/usr/bin/env python3
"""Keep a sense log to its days: rotate once a day, keep N days or a size cap, whichever comes first.

Argus's terms (2026-12-21, forge #1337): wire.jsonl and capture_gap.jsonl, 14 days or a
size cap, whichever comes first; review before it runs (his rule R1).

- A log is rotated (renamed to NAME-YYYY-MM-DD.jsonl, the UTC day of its NEWEST line, so
  nothing in it is removed before it is keep_days old) only
  when its first line is from an earlier UTC day AND the Watcher reporter has read it to
  the end (its cursor has the same inode and offset = size). So the reporter never loses a
  line: if it has not caught up, rotation waits for the next run. The writers reopen the
  log on every run (O_APPEND|O_CREAT), so the next line starts a fresh file.
- Rotated files older than keep_days are removed; then, while a log's family (current +
  rotated) is over max_bytes, its oldest rotated file goes. The current file is never cut.
- Touches nothing but the files named in the config; no network; reboots and stops nothing.
Prints one JSON object (and appends it to the config's own log, if given).
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys

ROTATED = re.compile(r"^(?P<stem>.+)-(?P<day>\d{4}-\d{2}-\d{2})\.jsonl$")


def line_day(line):
    try:
        t = json.loads(line).get("t", "")
        return datetime.fromisoformat(t).astimezone(timezone.utc).date()
    except (ValueError, AttributeError, TypeError):
        return None


def first_day(path: Path):
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            return line_day(fh.readline())
    except OSError:
        return None


def last_day(path: Path):
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 65536))
            lines = [l for l in fh.read().splitlines() if l.strip()]
        return line_day(lines[-1].decode("utf-8", "replace")) if lines else None
    except OSError:
        return None


def reporter_done(path: Path, state_file) -> bool:
    """True when the reporter has read this log to its end (or no reporter is configured)."""
    if not state_file:
        return True
    try:
        cursor = json.loads(Path(state_file).read_text()).get("cursors", {}).get(str(path))
        st = path.stat()
    except (OSError, ValueError):
        return False
    return bool(cursor) and cursor.get("inode") == st.st_ino and cursor.get("offset") == st.st_size


def family(path: Path):
    out = []
    for p in path.parent.iterdir():
        m = ROTATED.match(p.name)
        if m and m["stem"] == path.stem and p.is_file() and not p.is_symlink():
            out.append((m["day"], p))
    return sorted(out)


def rotate_one(path: Path, today, keep_days: int, max_bytes: int, state_file, dry_run=False) -> dict:
    result = {"log": path.name, "rotated": None, "removed": [], "waiting": None}
    if path.is_file() and not path.is_symlink():
        day = first_day(path)
        if day is not None and day < today:
            if reporter_done(path, state_file):
                newest = last_day(path) or day          # named by its newest line, so it is kept
                target = path.with_name(f"{path.stem}-{newest.isoformat()}.jsonl")   # keep_days after that
                if target.exists():
                    result["waiting"] = f"{target.name} already exists"
                else:
                    if not dry_run:
                        os.rename(path, target)
                    result["rotated"] = target.name
            else:
                result["waiting"] = "the reporter has not read it to the end yet"
    cutoff = (today - timedelta(days=keep_days)).isoformat()
    rotated = family(path)
    for day, p in list(rotated):
        if day < cutoff:
            if not dry_run:
                p.unlink()
            result["removed"].append(p.name)
            rotated.remove((day, p))
    size = (path.stat().st_size if path.is_file() else 0) + sum(p.stat().st_size for _, p in rotated)
    while size > max_bytes and rotated:
        day, p = rotated.pop(0)
        size -= p.stat().st_size
        if not dry_run:
            p.unlink()
        result["removed"].append(p.name)
    result["family_bytes"] = size
    return result


def run(config: dict, now=None, dry_run=False) -> dict:
    today = (now or datetime.now(timezone.utc)).date()
    keep, cap = int(config.get("keep_days", 14)), int(config.get("max_bytes", 32 * 1024 * 1024))
    if keep < 1 or cap < 1024 * 1024:
        raise ValueError("keep_days must be at least 1 and max_bytes at least 1 MiB")
    out = {"t": datetime.now(timezone.utc).isoformat(timespec="seconds"), "ok": True, "dry_run": dry_run,
           "keep_days": keep, "max_bytes": cap,
           "logs": [rotate_one(Path(p), today, keep, cap, config.get("reporter_state"), dry_run)
                    for p in config["logs"]]}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    try:
        config = json.loads(Path(a.config).read_text())
        result = run(config, dry_run=a.dry_run)
    except (OSError, ValueError, KeyError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    line = json.dumps(result, sort_keys=True)
    if config.get("log") and not a.dry_run:
        fd = os.open(config["log"], os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
