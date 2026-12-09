#!/usr/bin/env python3
"""Small private, date-indexed journal shared by Noobian agents and tools."""

from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from zoneinfo import ZoneInfo

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
DAY = re.compile(r"\d{4}-\d{2}-\d{2}\Z")
HEADER = re.compile(r"(?m)^##\s+(\d{4}-\d{2}-\d{2})([^\n]*)\n")
MAX_TEXT = 100_000
SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS entries_day_idx ON entries(day);
CREATE TABLE IF NOT EXISTS entries_archive (
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    text TEXT NOT NULL,
    condensed_into INTEGER NOT NULL,
    archived_at TEXT NOT NULL
);
"""
MAX_CONDENSE = 200


def valid_day(value: str) -> str:
    if not isinstance(value, str) or not DAY.fullmatch(value):
        raise ValueError("date must be YYYY-MM-DD")
    date.fromisoformat(value)
    return value


def journal_path(name: str | None = None) -> Path:
    if name is None:
        name = os.environ.get("NOOB_NAME")
    if not name:
        try:
            relative = Path.cwd().resolve().relative_to(NOOBIA.resolve())
            name = relative.parts[0]
        except (ValueError, IndexError):
            pass
    if not name:
        try:
            from noob import Noob  # installed autonomous runtime
            profile = Noob.load()
            if profile.name != "noob":
                return profile.home / "memory" / "journal.sqlite3"
        except (ImportError, OSError, ValueError):
            pass
        raise ValueError("set NOOB_NAME or run from a Noob's workspace")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name):
        raise ValueError("invalid Noob name")
    name = {"gwyn": "gwyn-app-nub"}.get(name.lower(), name.lower())
    if name in {"common", "docs", "council"}:
        raise ValueError("journal owner must be a Noob")
    workspace = NOOBIA / name
    if not workspace.is_dir():
        try:
            from noob import Noob
            profile = Noob.load()
            if profile.name.lower() == name.lower():
                return profile.home / "memory" / "journal.sqlite3"
        except (ImportError, OSError, ValueError):
            pass
        raise ValueError("Noob workspace not found")
    return workspace / "private" / "journal.sqlite3"


def connect(path: Path, *, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
    else:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        db = sqlite3.connect(path, timeout=10)
        db.executescript(SCHEMA)
        os.chmod(path, 0o600)
    db.row_factory = sqlite3.Row
    return db


def add(path: Path, text: str, day: str | None = None) -> dict:
    if not isinstance(text, str) or not text.strip() or len(text.encode("utf-8")) > MAX_TEXT:
        raise ValueError("entry must contain 1..100000 UTF-8 bytes")
    day = valid_day(day or datetime.now(ZoneInfo("Europe/Sofia")).date().isoformat())
    with closing(connect(path)) as db, db:
        cursor = db.execute("INSERT INTO entries(day,text) VALUES(?,?)", (day, text))
    return {"id": cursor.lastrowid, "day": day}


def entries(path: Path, *, day: str | None = None) -> list[dict]:
    if day is not None:
        day = valid_day(day)
    with closing(connect(path, readonly=True)) as db:
        query = "SELECT id,day,text FROM entries"
        rows = db.execute(query + (" WHERE day=?" if day else "") + " ORDER BY day,id",
                          (day,) if day else ())
        return [dict(row) for row in rows]


def _has_archive(db: sqlite3.Connection) -> bool:
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='entries_archive'").fetchone() is not None


def archived(path: Path, *, day: str | None = None) -> list[dict]:
    """Entries that were joined into a summary: kept forever, readable here."""
    if day is not None:
        day = valid_day(day)
    with closing(connect(path, readonly=True)) as db:
        if not _has_archive(db):
            return []
        query = "SELECT id,day,text,condensed_into FROM entries_archive"
        rows = db.execute(query + (" WHERE day=?" if day else "") + " ORDER BY day,id",
                          (day,) if day else ())
        return [dict(row) for row in rows]


def days(path: Path) -> list[dict]:
    """Per day: how many entries and how long they are, to find the busy days."""
    with closing(connect(path, readonly=True)) as db:
        rows = db.execute("SELECT day, COUNT(*) AS entries, SUM(LENGTH(text)) AS characters "
                          "FROM entries GROUP BY day ORDER BY day")
        return [dict(row) for row in rows]


def condense(path: Path, ids: list[int], text: str) -> dict:
    """Join entries of ONE day into one summary written by the journal's owner.

    Nothing is deleted: the joined entries move, unchanged and with their ids,
    to entries_archive (condensed_into = the summary's id), all in one
    transaction; ``archived`` still reads them and ``export`` still carries them.
    """
    if not isinstance(ids, list) or not 2 <= len(ids) <= MAX_CONDENSE or \
            not all(type(i) is int for i in ids) or len(set(ids)) != len(ids):
        raise ValueError(f"condense needs 2..{MAX_CONDENSE} different entry ids")
    if not isinstance(text, str) or not text.strip() or len(text.encode("utf-8")) > MAX_TEXT:
        raise ValueError("the summary must contain 1..100000 UTF-8 bytes")
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        marks = ",".join("?" * len(ids))
        rows = db.execute(f"SELECT id,day,text FROM entries WHERE id IN ({marks}) ORDER BY id", ids).fetchall()
        if len(rows) != len(ids):
            missing = sorted(set(ids) - {r["id"] for r in rows})
            raise ValueError(f"no such entries: {missing}")
        dayset = {r["day"] for r in rows}
        if len(dayset) != 1:
            raise ValueError("condense joins entries of one day; these are from " + ", ".join(sorted(dayset)))
        day = dayset.pop()
        new_id = db.execute("INSERT INTO entries(day,text) VALUES(?,?)", (day, text)).lastrowid
        now = datetime.now(ZoneInfo("Europe/Sofia")).isoformat(timespec="seconds")
        db.executemany("INSERT INTO entries_archive(id,day,text,condensed_into,archived_at) VALUES(?,?,?,?,?)",
                       [(r["id"], r["day"], r["text"], new_id, now) for r in rows])
        db.execute(f"DELETE FROM entries WHERE id IN ({marks})", ids)
    return {"id": new_id, "day": day, "joined": len(rows),
            "note": "the joined entries are kept in your archive (action 'archived')"}


def export(path: Path) -> bytes:
    """Stable snapshot for Argus; a read transaction excludes half-written entries.

    Joined entries are exported too (key "archived", only when there are any),
    so Argus never loses one.
    """
    doc = {"format": "noobia-journal-v1", "entries": entries(path)}
    old = archived(path)
    if old:
        doc["archived"] = old
    return (json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def import_markdown(path: Path, source: Path) -> dict:
    """One-time copy of dated Markdown sections. Never edits the source."""
    original, parsed, _ = parse_markdown(source)
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM entries LIMIT 1").fetchone():
            raise ValueError("journal already contains entries; refusing duplicate import")
        db.executemany("INSERT INTO entries(day,text) VALUES(?,?)", parsed)
    if source.read_bytes() != original:
        raise ValueError("Markdown source changed during import; verify entries")
    return {"imported": len(parsed), "source_preserved": True}


def parse_markdown(source: Path) -> tuple[bytes, list[tuple[str, str]], dict]:
    if source.is_symlink() or not source.is_file() or source.stat().st_size > 2_000_000:
        raise ValueError("unsafe Markdown source")
    original = source.read_bytes()
    content = original.decode("utf-8")
    matches = list(HEADER.finditer(content))
    all_headings = len(re.findall(r"(?m)^##\s+", content))
    parsed = []
    for index, match in enumerate(matches):
        day = valid_day(match.group(1))
        tail = content[match.end():matches[index + 1].start() if index + 1 < len(matches) else None].strip()
        heading = match.group(2).strip(" —-\t")
        text = (heading + "\n\n" + tail).strip() if heading else tail
        if text:
            if len(text.encode("utf-8")) > MAX_TEXT:
                raise ValueError("Markdown section exceeds entry limit")
            parsed.append((day, text))
    return original, parsed, {"headings": all_headings, "dated": len(matches),
                              "empty": len(matches) - len(parsed),
                              "undated_or_malformed": all_headings - len(matches)}


def verify_markdown(path: Path, source: Path) -> dict:
    """Verify source preservation and that every importable section survives."""
    original, parsed, heading_counts = parse_markdown(source)
    with closing(connect(path, readonly=True)) as db:
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        rows = [tuple(row) for row in db.execute("SELECT day,text FROM entries")]
    missing = Counter(parsed) - Counter(rows)
    if source.read_bytes() != original:
        raise ValueError("Markdown source changed during verification")
    report = {"source_sha256": hashlib.sha256(original).hexdigest(),
              "export_sha256": hashlib.sha256(export(path)).hexdigest(),
              "source_entries": len(parsed), "database_entries": len(rows),
              "missing_entries": sum(missing.values()), "integrity": integrity,
              **heading_counts}
    if integrity != "ok" or missing:
        raise ValueError("journal verification failed: " + json.dumps(report))
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--noob", help="Owner on this machine; defaults to NOOB_NAME or workspace")
    commands = parser.add_subparsers(dest="command", required=True)
    write = commands.add_parser("add")
    write.add_argument("text", nargs="?", help="Entry text; stdin if omitted")
    write.add_argument("--date")
    listing = commands.add_parser("list")
    listing.add_argument("--date")
    commands.add_parser("export")
    migration = commands.add_parser("import-markdown")
    migration.add_argument("source", type=Path)
    verification = commands.add_parser("verify-markdown")
    verification.add_argument("source", type=Path)
    args = parser.parse_args(argv)
    try:
        path = journal_path(args.noob)
        if args.command == "add":
            result = add(path, args.text if args.text is not None else sys.stdin.read(MAX_TEXT + 1), args.date)
        elif args.command == "list":
            result = entries(path, day=args.date)
        elif args.command == "export":
            sys.stdout.buffer.write(export(path))
            return 0
        elif args.command == "verify-markdown":
            result = verify_markdown(path, args.source)
        else:
            result = import_markdown(path, args.source)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, sqlite3.Error, ValueError, UnicodeError) as exc:
        print(f"noobia-journal: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
