#!/usr/bin/env python3
"""Keep exact, append-only snapshots of registered Noobian journals on Argus."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys

from argus_history import connect as history_connect


NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
DEFAULT_DB = NOOBIA / "argus/data/history.sqlite3"
MAX_JOURNAL_BYTES = 2 * 1024 * 1024
SOURCES = {
    "Aria": "aria/private/journal.sqlite3",
    "Banshee": "banshee/private/journal.sqlite3",
    "Dushich": "dushich/private/journal.sqlite3",
    "Gwyn": "gwyn-app-nub/private/journal.sqlite3",
    "Iris": "/home/iris/iris-noobia/memory/journal.sqlite3",   # on her NanoPi; read by argus_journal_sync.iris_export
    "Aigel": "aigel/private/journal.sqlite3",
    "Lynx": "/var/lib/noobia/memory/journal.sqlite3",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS journal_snapshots (
    snapshot_id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    source_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    source_mtime_ns INTEGER NOT NULL,
    captured_at TEXT NOT NULL,
    raw_bytes BLOB NOT NULL,
    UNIQUE(source, sha256)
);
CREATE INDEX IF NOT EXISTS journal_snapshots_source_idx
    ON journal_snapshots(source, snapshot_id);
"""


def connect(path=DEFAULT_DB):
    connection = history_connect(path)
    connection.executescript(SCHEMA)
    return connection


def capture(connection, source, data, source_mtime_ns):
    if source not in SOURCES:
        raise ValueError("unregistered journal source")
    if not isinstance(source_mtime_ns, int) or source_mtime_ns < 0:
        raise ValueError("invalid source modification time")
    if not isinstance(data, bytes) or not data or len(data) > MAX_JOURNAL_BYTES:
        raise ValueError("journal must be 1 byte to 2 MiB")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("journal is not UTF-8") from error
    digest = hashlib.sha256(data).hexdigest()
    with connection:
        cursor = connection.execute(
            "INSERT OR IGNORE INTO journal_snapshots"
            "(source,source_path,sha256,source_mtime_ns,captured_at,raw_bytes) "
            "VALUES(?,?,?,?,?,?)",
            (source, SOURCES[source], digest, source_mtime_ns,
             datetime.now(timezone.utc).isoformat(timespec="seconds"), data),
        )
    return {"source": source, "source_path": SOURCES[source], "sha256": digest,
            "bytes": len(data), "snapshot_added": cursor.rowcount}


def status(connection):
    rows = connection.execute(
        "SELECT source,COUNT(*),MAX(snapshot_id) FROM journal_snapshots "
        "GROUP BY source ORDER BY source"
    ).fetchall()
    return {source: {"versions": count, "latest_snapshot_id": latest}
            for source, count, latest in rows}


def latest_entries(connection, source):
    if source not in SOURCES:
        raise ValueError("unregistered journal source")
    row = connection.execute(
        "SELECT snapshot_id,sha256,raw_bytes FROM journal_snapshots "
        "WHERE source=? ORDER BY snapshot_id DESC LIMIT 1", (source,)).fetchone()
    if row is None:
        return {"source": source, "entries": [], "snapshot_id": None}
    try:
        payload = json.loads(row[2])
    except (ValueError, UnicodeError) as error:
        raise ValueError("latest journal snapshot is legacy Markdown") from error
    if payload.get("format") != "noobia-journal-v1" or not isinstance(payload.get("entries"), list):
        raise ValueError("invalid journal export")
    return {"source": source, "snapshot_id": row[0],
            "sha256": row[1], "entries": payload["entries"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    commands = parser.add_subparsers(dest="command", required=True)
    capture_command = commands.add_parser("capture")
    capture_command.add_argument("source", choices=sorted(SOURCES))
    capture_command.add_argument("--mtime-ns", type=int, required=True)
    commands.add_parser("status")
    latest = commands.add_parser("latest-entries")
    latest.add_argument("source", choices=sorted(SOURCES))
    args = parser.parse_args(argv)
    try:
        with closing(connect(args.db)) as connection:
            if args.command == "capture":
                result = capture(connection, args.source,
                                 sys.stdin.buffer.read(MAX_JOURNAL_BYTES + 1), args.mtime_ns)
            elif args.command == "status":
                result = status(connection)
            else:
                result = latest_entries(connection, args.source)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"argus-journals: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
