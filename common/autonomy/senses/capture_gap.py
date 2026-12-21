#!/usr/bin/env python3
"""Capture-gap sense: is a Noob's record keeping up? (Watcher stage 1.1, Argus first.)

Read-only and local. It opens the configured SQLite databases read-only, reads the
newest timestamp of each feed, compares the notes it holds with the archived note ids
Nexus pushes to the machine (it never asks), and looks at its job queue. It sends
no packet and changes nothing but its own state and log.

Rules it keeps (WATCHER-OF-NOOBIA.md):
- Ages mean nothing while the clock is unsynced (a Pi without RTC restores the
  saved shutdown time at boot), so age checks wait for NTP.
- Every run leaves one line in its own log, including the runs that noticed
  nothing. Every sense line carries the boot id.
- Principle 10: above `pause_temp_c` it reads nothing and logs that it paused.

  capture_gap.py --config CONFIG.json [--dry-run]

Prints one JSON result. Exit 0 on a completed run (paused counts), 1 on error.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.sensekit.kit import Event, run_sense  # noqa: E402
from common.autonomy.senses.base import boot_id, clock_synced, log_run, temperature_c  # noqa: E402

NAME = "capture"
URGENT, WARN, ROUTINE = 1, 3, 5


def open_ro(db: str) -> sqlite3.Connection:
    """Open read-only, also from a read-only folder (the sandbox).

    A WAL database whose last writer closed cleanly has no -wal/-shm files, and a read-only
    reader cannot create them there ("unable to open database file", tested on SQLite 3.46.1
    under ProtectSystem=strict). With no -wal file, every commit is in the main file, so an
    immutable read is exact. With a -wal file present, the normal read works and sees it."""
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
        con.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
        return con
    except sqlite3.OperationalError:
        if Path(db + "-wal").exists():
            raise
        return sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True, timeout=5)


def read_one(db: str, sql: str):
    """One value from a database opened read-only; a missing database reads as None."""
    if not Path(db).is_file():
        return None
    con = open_ro(db)
    try:
        con.execute("PRAGMA query_only = ON")
        row = con.execute(sql).fetchone()
        return row[0] if row else None
    finally:
        con.close()


def age_hours(stamp, now: float):
    if not stamp:
        return None
    when = datetime.fromisoformat(str(stamp))
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return round((now - when.timestamp()) / 3600, 1)


def pushed_value(path: str, key: str, kind=int):
    """A value Nexus pushed into a local file, e.g. key 'forge.max_archived_note_id'."""
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        for part in key.split("."):
            value = value[part]
        return kind(value)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def id_ranges(text) -> set[int]:
    """The ids in "1-9,12,14-20" (forge_db.archived_note_ranges)."""
    if not isinstance(text, str):
        raise TypeError("ranges come as text")
    ids: set[int] = set()
    for part in filter(None, text.split(",")):
        first, _, last = part.partition("-")
        ids.update(range(int(first), int(last or first) + 1))
    return ids


def read_ids(db: str, sql: str):
    """A set of ids from a database opened read-only; a missing database reads as None."""
    if not Path(db).is_file():
        return None
    con = open_ro(db)
    try:
        con.execute("PRAGMA query_only = ON")
        return {int(row[0]) for row in con.execute(sql)}
    finally:
        con.close()


def some(ids: list[int]) -> str:
    """Ids for one sense line: the first ten, and how many more there are."""
    return ",".join(map(str, ids[:10])) + (f" and {len(ids) - 10} more" if len(ids) > 10 else "")


class CaptureGap:
    def __init__(self, config: dict, now_fn=time.time, synced_fn=clock_synced, temp_fn=temperature_c):
        self.config, self.now_fn, self.synced_fn, self.temp_fn = config, now_fn, synced_fn, temp_fn

    def observe(self) -> dict:
        c = self.config
        now = self.now_fn()
        obs = {"boot": boot_id(c.get("boot_id_file", "/proc/sys/kernel/random/boot_id")),
               "synced": self.synced_fn(), "temp_c": self.temp_fn()}
        if obs["temp_c"] is not None and obs["temp_c"] >= c.get("pause_temp_c", 80):
            obs["paused"] = True
            return obs
        obs["feeds"] = {f["name"]: age_hours(read_one(f["db"], f["sql"]), now) for f in c.get("feeds", [])}
        notes = c.get("notes")
        if notes:
            obs["notes"] = {"have": read_one(notes["db"], notes["sql"]),
                            "forge": pushed_value(notes["pushed"], notes["pushed_key"])}
            if notes.get("ids_sql"):        # exact, both ways; without it, or before Nexus pushes ids: newest id only
                archived = pushed_value(notes["pushed"], notes["pushed_ids_key"], id_ranges)
                held = read_ids(notes["db"], notes["ids_sql"])
                if archived and held is not None:
                    obs["notes"].update(archived=len(archived), held=len(held),
                                        missing=sorted(archived - held), extra=sorted(held - archived))
        jobs = c.get("jobs")
        if jobs:
            stuck = f"-{int(jobs.get('stuck_min', 30))} minutes"
            obs["jobs"] = {
                "failed": read_one(jobs["db"], "SELECT count(*) FROM jobs WHERE state='failed'") or 0,
                "stuck": read_one(jobs["db"], "SELECT count(*) FROM jobs WHERE state='running' AND "
                                  f"julianday(started_at) < julianday('now', '{stuck}')") or 0,
            }
        return obs

    def detect(self, prev: dict, obs: dict, now: float):
        events, state, boot = [], dict(prev), obs["boot"]
        c = self.config

        def say(event, priority, text, **fields):
            events.append(Event(event, {"boot": boot, **fields}, text, priority=priority))

        if prev.get("boot") and prev["boot"] != boot:
            say("boot.new", ROUTINE, "a new boot since the last look", prev=prev["boot"])
        state["boot"] = boot
        if obs.get("paused"):
            return events, state
        if obs["synced"] != prev.get("synced", True):
            if obs["synced"]:
                say("clock.synced", ROUTINE, "the clock is synced; ages are meaningful again")
            else:
                say("clock.unsynced", WARN, "the clock is not synced; age checks wait")
        state["synced"] = obs["synced"]

        stale = dict(prev.get("stale", {}))
        if obs["synced"]:
            for f in c.get("feeds", []):
                name, age = f["name"], obs["feeds"].get(f["name"])
                now_stale = age is None or age > f["max_age_h"]
                if now_stale and not stale.get(name):
                    say("gap.stale", URGENT, f"{name} has not been captured for {age} h"
                        if age is not None else f"{name} has never been captured", feed=name, age_h=age)
                elif stale.get(name) and not now_stale:
                    say("gap.fresh", ROUTINE, f"{name} captured again", feed=name, age_h=age)
                stale[name] = now_stale
        state["stale"] = stale

        notes = obs.get("notes")
        if notes and notes["have"] is not None and notes["forge"] is not None:
            exact = "missing" in notes
            behind = len(notes["missing"]) if exact else notes["forge"] - notes["have"]
            since = prev.get("behind_since") if behind > 0 else None
            if behind > 0 and since is None:
                since = now
            grace_s = c["notes"].get("grace_h", 2) * 3600
            was = prev.get("notes_behind", False)
            is_behind = behind > 0 and now - since >= grace_s
            if is_behind and not was:
                say("notes.behind", URGENT, f"{behind} archived Forge notes are not in the record yet"
                    + (f": {some(notes['missing'])}" if exact else ""),
                    have=notes["have"], forge=notes["forge"], behind=behind)
            elif was and behind <= 0:
                say("notes.caught_up", ROUTINE, "the record holds every archived Forge note",
                    have=notes["have"], forge=notes["forge"])
            state.update(behind_since=since, notes_behind=is_behind if behind > 0 else False)
            if exact:       # ahead: usually a note opened again after it was archived; said once, never an alarm
                extra = notes["extra"]
                since = prev.get("extra_since", now) if extra == prev.get("extra", []) else now
                told = prev.get("extra_told", [])
                if extra != told and now - since >= grace_s:
                    if extra:
                        say("notes.ahead", ROUTINE, f"the record holds {len(extra)} Forge notes that are not in the "
                            f"archive now (opened again, perhaps): {some(extra)}", ahead=len(extra))
                    told = extra
                state.update(extra=extra, extra_since=since, extra_told=told)

        jobs = obs.get("jobs")
        if jobs:
            if jobs["failed"] > prev.get("failed", 0):
                say("jobs.failed", URGENT, f"{jobs['failed']} jobs failed", failed=jobs["failed"])
            if jobs["stuck"] and not prev.get("stuck"):
                say("jobs.stuck", WARN, f"{jobs['stuck']} jobs running too long", stuck=jobs["stuck"])
            state.update(failed=jobs["failed"], stuck=jobs["stuck"])
        return events, state




def run(config: dict, dry_run: bool = False, sense_mod=None, **kw) -> tuple[dict, int]:
    watcher = CaptureGap(config, **kw)
    seen = {}

    def observe():
        seen.update(watcher.observe())
        return seen

    result, code = run_sense(NAME, observe, watcher.detect, dry_run=dry_run,
                             state_file=config["state"], now=watcher.now_fn(),
                             sense_mod=None if dry_run else sense_mod)
    if not dry_run:
        log_run(config["log"], result, seen)
    return result, code


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True)
    parser.add_argument("--dry-run", action="store_true", help="observe and print; emit, save and log nothing")
    args = parser.parse_args(argv)
    try:
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
        from common.autonomy import sense
        result, code = run(config, dry_run=args.dry_run, sense_mod=sense)
    except Exception as exc:  # one honest line for the caller, never a traceback
        print(json.dumps({"ok": False, "sense": NAME, "error": f"{type(exc).__name__}: {exc}"}))
        return 1
    print(json.dumps(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
