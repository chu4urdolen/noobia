#!/usr/bin/env python3
"""Argus's append-only local evidence index for his existing event archive."""

import argparse
import base64
from collections import Counter
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from argus_forge_feed import MAX_FEED_BYTES, aware_utc, parse_feed


NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
DEFAULT_DB = NOOBIA / "argus/data/history.sqlite3"
DEFAULT_ARCHIVE = NOOBIA / "archive"
LEDGER_FORMAT_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS file_snapshots (
    snapshot_id INTEGER PRIMARY KEY,
    source_path TEXT NOT NULL,
    file_sha256 TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    byte_count INTEGER NOT NULL,
    raw_bytes BLOB NOT NULL,
    UNIQUE(source_path, file_sha256)
);
CREATE TABLE IF NOT EXISTS raw_records (
    record_id INTEGER PRIMARY KEY,
    source_path TEXT NOT NULL,
    line_sha256 TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    first_snapshot_id INTEGER NOT NULL REFERENCES file_snapshots(snapshot_id),
    first_line INTEGER NOT NULL,
    UNIQUE(source_path, line_sha256)
);
CREATE TABLE IF NOT EXISTS snapshot_records (
    snapshot_id INTEGER NOT NULL REFERENCES file_snapshots(snapshot_id),
    line_number INTEGER NOT NULL,
    record_id INTEGER NOT NULL REFERENCES raw_records(record_id),
    PRIMARY KEY(snapshot_id, line_number)
);
CREATE TABLE IF NOT EXISTS events (
    record_id INTEGER PRIMARY KEY REFERENCES raw_records(record_id),
    event_id TEXT NOT NULL,
    event_date TEXT,
    recorded_at TEXT NOT NULL,
    event_type TEXT NOT NULL,
    title TEXT,
    summary TEXT NOT NULL,
    participants_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_date_idx ON events(event_date, event_id);
CREATE INDEX IF NOT EXISTS events_id_idx ON events(event_id);
CREATE TABLE IF NOT EXISTS forge_exports (
    export_id INTEGER PRIMARY KEY,
    sha256 TEXT NOT NULL UNIQUE,
    since_utc TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    raw_bytes BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS forge_records (
    stable_key TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    kind TEXT NOT NULL,
    source_id TEXT NOT NULL,
    occurred_at TEXT,
    observed_at TEXT,
    project TEXT,
    actor TEXT,
    raw_json TEXT NOT NULL,
    first_export_id INTEGER NOT NULL REFERENCES forge_exports(export_id),
    PRIMARY KEY(stable_key,content_sha256)
);
CREATE INDEX IF NOT EXISTS forge_records_time_idx ON forge_records(kind,occurred_at);
CREATE TABLE IF NOT EXISTS forge_export_records (
    export_id INTEGER NOT NULL REFERENCES forge_exports(export_id),
    stable_key TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    PRIMARY KEY(export_id,stable_key),
    FOREIGN KEY(stable_key,content_sha256) REFERENCES forge_records(stable_key,content_sha256)
);
CREATE TABLE IF NOT EXISTS daily_ledgers (
    ledger_id INTEGER PRIMARY KEY,
    local_date TEXT NOT NULL,
    version INTEGER NOT NULL,
    source_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    markdown TEXT NOT NULL,
    UNIQUE(local_date,version),
    UNIQUE(local_date,source_digest)
);
CREATE TABLE IF NOT EXISTS mysticism (
    id INTEGER PRIMARY KEY,
    observed_date TEXT,
    recorded_at TEXT NOT NULL,
    title TEXT NOT NULL,
    account TEXT NOT NULL,
    evidence_type TEXT NOT NULL CHECK(evidence_type IN ('observation','testimony','document','hypothesis')),
    source_ref TEXT NOT NULL,
    source_sha256 TEXT,
    alternative_explanations TEXT NOT NULL DEFAULT '',
    assessment TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'unverified' CHECK(status IN ('unverified','investigating','corroborated','explained','inconclusive'))
);
CREATE INDEX IF NOT EXISTS mysticism_date_idx ON mysticism(observed_date,id);
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY,
    memory_date TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    source_path TEXT,
    source_sha256 TEXT,
    wall_visible INTEGER NOT NULL DEFAULT 0 CHECK(wall_visible IN (0,1)),
    CHECK((source_path IS NULL AND source_sha256 IS NULL) OR
          (source_path IS NOT NULL AND source_sha256 IS NOT NULL)),
    UNIQUE(source_path,source_sha256)
);
CREATE INDEX IF NOT EXISTS memories_date_idx ON memories(memory_date DESC,id DESC);
-- Argus's operations log: entries of `memories` he has marked as sweeps, captures or job states. Marked, not moved:
-- every entry keeps its number and text, and the latest mark wins.
CREATE TABLE IF NOT EXISTS memory_marks (
    id INTEGER PRIMARY KEY,
    memory_id INTEGER NOT NULL REFERENCES memories(id),
    kind TEXT NOT NULL CHECK(kind IN ('operations','memory')),
    marked_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS memory_marks_idx ON memory_marks(memory_id,id);
"""

# True for an entry whose latest mark says operations (m = memories).
IS_OPERATIONS = ("coalesce((SELECT k.kind FROM memory_marks k WHERE k.memory_id=m.id "
                 "ORDER BY k.id DESC LIMIT 1),'memory')='operations'")


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(db_path):
    if db_path.is_symlink():
        raise ValueError(f"database path is a symlink: {db_path}")
    db_path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if not db_path.exists():
        descriptor = os.open(db_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(descriptor)
    connection = sqlite3.connect(db_path)
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA journal_mode=WAL")
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version not in (0, 1, 2, 3, 4):
        connection.close()
        raise ValueError(f"unsupported history schema version: {version}")
    connection.executescript(SCHEMA)
    if version < 4:
        connection.execute("PRAGMA user_version=4")
    return connection


def memory_date(value):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("memory date must be YYYY-MM-DD")
    datetime.strptime(value, "%Y-%m-%d")
    return value


def add_memory(connection, day, title, body, *, wall=False, source_path=None, source_sha256=None):
    day = memory_date(day)
    title = title.strip()
    if not 1 <= len(title) <= 200 or not body.strip() or len(body.encode("utf-8")) > 100_000:
        raise ValueError("memory title must be 1..200 characters and body 1..100000 bytes")
    if source_path is not None:
        old = connection.execute(
            "SELECT id FROM memories WHERE source_path=? AND source_sha256=?",
            (source_path, source_sha256)).fetchone()
        if old:
            return {"id": old[0], "added": False}
    cursor = connection.execute(
        "INSERT INTO memories(memory_date,recorded_at,title,body,source_path,source_sha256,wall_visible) "
        "VALUES(?,?,?,?,?,?,?)",
        (day, now_utc(), title, body, source_path, source_sha256, int(wall)))
    return {"id": cursor.lastrowid, "added": True}


def import_memory_reports(connection, directory):
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("memory report directory is unavailable or a symlink")
    results = []
    for path in sorted(directory.glob("????-??-??-daily-report.md")):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"memory report is not a regular file: {path}")
        raw = path.read_bytes()
        if len(raw) > 100_000:
            raise ValueError(f"memory report is too large: {path}")
        body = raw.decode("utf-8")
        title = body.splitlines()[0].removeprefix("# ").strip()
        if not body.startswith("# "):
            raise ValueError(f"memory report has no title: {path}")
        result = add_memory(connection, path.name[:10], title, body, wall=True,
                            source_path=str(path), source_sha256=hashlib.sha256(raw).hexdigest())
        results.append({"path": str(path), **result})
    return results


def mark_memories(connection, ids, kind):
    """Say which entries are operations (or memories after all). Nothing is moved or deleted."""
    known = {row[0] for row in connection.execute("SELECT id FROM memories")}
    missing = sorted(set(ids) - known)
    if missing:
        raise ValueError(f"no such memory: {missing}")
    connection.executemany("INSERT INTO memory_marks(memory_id,kind,marked_at) VALUES(?,?,?)",
                           [(number, kind, now_utc()) for number in sorted(set(ids))])
    return {"marked": sorted(set(ids)), "kind": kind}


def list_memories(connection, *, wall_only=False, limit=20, operations=False):
    if not 1 <= limit <= 100:
        raise ValueError("limit must be 1..100")
    rows = connection.execute(
        "SELECT m.id,m.memory_date,m.recorded_at,m.title,m.body,m.source_path,m.source_sha256,m.wall_visible "
        "FROM memories m WHERE (?=0 OR m.wall_visible=1) AND "
        f"({IS_OPERATIONS})=? AND "
        "(m.source_path IS NULL OR NOT EXISTS "
        "(SELECT 1 FROM memories newer WHERE newer.source_path=m.source_path AND newer.id>m.id)) "
        "ORDER BY m.memory_date DESC,m.id DESC LIMIT ?", (int(wall_only), int(operations), limit)).fetchall()
    return [dict(zip(("id", "date", "recorded_at", "title", "body", "source_path",
                      "source_sha256", "wall_visible"), row)) for row in rows]


def parse_record(line, path, line_number):
    try:
        item = json.loads(line)
        if not isinstance(item, dict):
            raise ValueError("expected a JSON object")
        for key in ("event_id", "recorded_at", "type", "summary"):
            if not isinstance(item.get(key), str) or not item[key]:
                raise ValueError(f"missing or invalid {key}")
        date = item.get("event_date")
        if date is not None:
            if not isinstance(date, str) or not date:
                raise ValueError("invalid event_date")
            # A year or month is valid historical precision; do not invent a day.
            if not re.fullmatch(r"\d{4}(?:-\d{2}(?:-\d{2})?)?", date):
                raise ValueError("invalid event_date precision")
            if len(date) == 10:
                datetime.strptime(date, "%Y-%m-%d")
        participants = item.get("participants", [])
        if not isinstance(participants, list):
            raise ValueError("invalid participants")
        return item
    except (json.JSONDecodeError, ValueError) as error:
        raise ValueError(f"{path}:{line_number}: {error}") from error


def import_file(connection, path, archive_root):
    source_path = str(path.relative_to(archive_root))
    data = path.read_bytes()
    file_hash = hashlib.sha256(data).hexdigest()
    if connection.execute(
        "SELECT 1 FROM file_snapshots WHERE source_path=? AND file_sha256=?",
        (source_path, file_hash),
    ).fetchone():
        return 0, 0
    lines = data.splitlines(keepends=True)
    parsed = []
    for number, raw_line in enumerate(lines, 1):
        if not raw_line.strip():
            continue
        try:
            line = raw_line.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError(f"{source_path}:{number}: invalid UTF-8") from error
        parsed.append((number, line, hashlib.sha256(raw_line).hexdigest(),
                       parse_record(line, source_path, number)))
    captured_at = now_utc()
    with connection:
        cursor = connection.execute(
            "INSERT INTO file_snapshots(source_path,file_sha256,captured_at,byte_count,raw_bytes) VALUES(?,?,?,?,?)",
            (source_path, file_hash, captured_at, len(data), data),
        )
        snapshot_id = cursor.lastrowid
        new_records = 0
        for number, line, line_hash, item in parsed:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO raw_records(source_path,line_sha256,raw_json,first_snapshot_id,first_line) "
                "VALUES(?,?,?,?,?)",
                (source_path, line_hash, line, snapshot_id, number),
            )
            new_records += cursor.rowcount
            record_id = connection.execute(
                "SELECT record_id FROM raw_records WHERE source_path=? AND line_sha256=?",
                (source_path, line_hash),
            ).fetchone()[0]
            connection.execute(
                "INSERT INTO snapshot_records(snapshot_id,line_number,record_id) VALUES(?,?,?)",
                (snapshot_id, number, record_id),
            )
            connection.execute(
                "INSERT OR IGNORE INTO events(record_id,event_id,event_date,recorded_at,event_type,title,summary,participants_json) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (record_id, item["event_id"], item.get("event_date"), item["recorded_at"],
                 item["type"], item.get("title"), item["summary"],
                 json.dumps(item.get("participants", []), ensure_ascii=False)),
            )
    return 1, new_records


def import_archive(connection, archive_root):
    archive_root = archive_root.resolve()
    events_dir = archive_root / "events"
    if not events_dir.is_dir():
        raise ValueError(f"archive events directory missing: {events_dir}")
    files = sorted(events_dir.glob("*/*.jsonl"))
    snapshots = records = 0
    for path in files:
        if not path.is_file() or not path.resolve().is_relative_to(events_dir.resolve()):
            raise ValueError(f"unsafe archive path: {path}")
        added_snapshots, added_records = import_file(connection, path, archive_root)
        snapshots += added_snapshots
        records += added_records
    return {"files_seen": len(files), "snapshots_added": snapshots, "records_added": records}


def events_on(connection, date, limit, offset=0):
    datetime.strptime(date, "%Y-%m-%d")
    rows = connection.execute(
        "SELECT e.event_id,e.event_date,e.recorded_at,e.event_type,e.title,e.summary,"
        "e.participants_json,r.record_id,r.source_path,r.first_line,r.line_sha256 "
        "FROM events e JOIN raw_records r USING(record_id) WHERE e.event_date=? "
        "ORDER BY e.event_id,r.record_id LIMIT ? OFFSET ?",
        (date, limit, offset),
    ).fetchall()
    return [dict(event_id=row[0], event_date=row[1], recorded_at=row[2],
                 event_type=row[3], title=row[4], summary=row[5],
                 participants=json.loads(row[6]), record_id=row[7],
                 source_path=row[8], source_line=row[9], sha256=row[10]) for row in rows]


def find_events(connection, query, limit, offset=0):
    if not query.strip():
        raise ValueError("query must not be empty")
    needle = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = connection.execute(
        "SELECT e.event_id,e.event_date,e.recorded_at,e.event_type,e.title,e.summary,"
        "e.participants_json,r.record_id,r.source_path,r.first_line,r.line_sha256 "
        "FROM events e JOIN raw_records r USING(record_id) "
        "WHERE e.event_id LIKE ? ESCAPE '\\' OR e.title LIKE ? ESCAPE '\\' "
        "OR e.summary LIKE ? ESCAPE '\\' OR e.participants_json LIKE ? ESCAPE '\\' "
        "ORDER BY e.event_date,e.event_id,r.record_id LIMIT ? OFFSET ?",
        (needle, needle, needle, needle, limit, offset),
    ).fetchall()
    return [dict(event_id=row[0], event_date=row[1], recorded_at=row[2],
                 event_type=row[3], title=row[4], summary=row[5],
                 participants=json.loads(row[6]), record_id=row[7],
                 source_path=row[8], source_line=row[9], sha256=row[10]) for row in rows]


def capture_forge(connection, data, since):
    since_utc = aware_utc(since, "since")
    if since_utc is None:
        raise ValueError("since is required")
    digest, records = parse_feed(data)
    if connection.execute("SELECT 1 FROM forge_exports WHERE sha256=?", (digest,)).fetchone():
        return {"sha256": digest, "snapshot_added": 0, "records_added": 0}
    with connection:
        cursor = connection.execute(
            "INSERT INTO forge_exports(sha256,since_utc,captured_at,raw_bytes) VALUES(?,?,?,?)",
            (digest, since_utc, now_utc(), data),
        )
        export_id = cursor.lastrowid
        added = 0
        for record in records:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO forge_records(stable_key,content_sha256,kind,source_id,"
                "occurred_at,observed_at,project,actor,raw_json,first_export_id) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (record["stable_key"], record["content_sha256"], record["kind"],
                 record["source_id"], record["occurred_at"], record["observed_at"],
                 record["project"], record["actor"],
                 json.dumps(record["raw_record"], ensure_ascii=False, sort_keys=True),
                 export_id),
            )
            added += cursor.rowcount
            connection.execute(
                "INSERT INTO forge_export_records(export_id,stable_key,content_sha256) VALUES(?,?,?)",
                (export_id, record["stable_key"], record["content_sha256"]),
            )
    return {"sha256": digest, "snapshot_added": 1, "records_added": added,
            "rows_seen": len(records)}


def forge_notes_on(connection, date):
    day = datetime.strptime(date, "%Y-%m-%d").date()
    sofia = ZoneInfo("Europe/Sofia")
    start = datetime.combine(day, datetime.min.time(), sofia).astimezone(timezone.utc)
    end = datetime.combine(day + timedelta(days=1), datetime.min.time(), sofia).astimezone(timezone.utc)
    rows = connection.execute(
        "SELECT f.stable_key,f.content_sha256,f.occurred_at,f.project,f.actor,f.raw_json "
        "FROM forge_records f WHERE f.kind='note' AND f.occurred_at>=? AND f.occurred_at<? "
        "AND f.first_export_id=(SELECT MAX(f2.first_export_id) FROM forge_records f2 "
        "WHERE f2.stable_key=f.stable_key) ORDER BY f.occurred_at,f.stable_key",
        (start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds")),
    ).fetchall()
    result = []
    for key, digest, occurred_at, project, actor, raw_json in rows:
        raw = json.loads(raw_json)
        paths = raw.get("paths", [])
        if isinstance(paths, str):
            try:
                paths = json.loads(paths)
            except json.JSONDecodeError:
                paths = []
        result.append({
            "stable_key": key,
            "sha256": digest,
            "occurred_at": occurred_at,
            "local_time": datetime.fromisoformat(occurred_at).astimezone(sofia).strftime("%H:%M"),
            "project": project,
            "actor": actor,
            "text": str(raw.get("note", "")),
            "paths": paths if isinstance(paths, list) else [],
        })
    return result


def compact_line(value, limit=500):
    normalized = " ".join(str(value).split())
    return normalized if len(normalized) <= limit else normalized[:limit - 1] + "…"


def build_ledger(connection, date):
    datetime.strptime(date, "%Y-%m-%d")
    archive = events_on(connection, date, 1_000_000_000)
    notes = forge_notes_on(connection, date)
    evidence = sorted([("archive", str(item["record_id"]), item["sha256"])
                       for item in archive] +
                      [("forge", item["stable_key"], item["sha256"])
                       for item in notes])
    source_digest = hashlib.sha256(json.dumps(
        {"format_version": LEDGER_FORMAT_VERSION, "evidence": evidence},
        separators=(",", ":"), sort_keys=True).encode()).hexdigest()
    existing = connection.execute(
        "SELECT version FROM daily_ledgers WHERE local_date=? AND source_digest=?",
        (date, source_digest),
    ).fetchone()
    if existing:
        return {"date": date, "version": existing[0], "reused": True,
                "archive_events": len(archive), "forge_notes": len(notes)}
    lines = [f"# Noobia evidence ledger — {date}", "", "Times are Europe/Sofia."
             " Source statements are recorded as evidence, not independently confirmed facts.",
             f"Ledger format: {LEDGER_FORMAT_VERSION}.", ""]
    projects = Counter(item["project"] or "unspecified" for item in notes)
    actors = Counter(item["actor"] or "unknown" for item in notes)
    lines.extend(("## Evidence overview",
                  f"- {len(archive)} explicitly dated archive event(s); "
                  f"{len(notes)} timed Forge note(s)."))
    if projects:
        lines.append("- Projects represented: " + ", ".join(
            f"{compact_line(name, 80)} ({count})" for name, count in sorted(projects.items())) + ".")
    if actors:
        lines.append("- Note authors: " + ", ".join(
            f"{compact_line(name, 60)} ({count})" for name, count in sorted(actors.items())) + ".")
    lines.append("")
    lines.append("## Date-only archive events")
    for item in archive:
        lines.append(f"- **{compact_line(item['title'] or item['event_type'], 120)}**: "
                     f"{compact_line(item['summary'])} "
                     f"[Argus {item['event_id']}, {item['source_path']}:{item['source_line']}, "
                     f"sha256:{item['sha256']}]")
    if not archive:
        lines.append("- No explicitly dated Argus archive events captured.")
    lines.extend(("", "## Timed Forge notes"))
    for item in notes:
        lines.append(f"- **{item['local_time']} — {compact_line(item['actor'] or 'unknown', 60)} "
                     f"on {compact_line(item['project'] or 'unspecified', 80)}**: "
                     f"{compact_line(item['text'])} "
                     f"[Forge {item['stable_key']}, sha256:{item['sha256']}]")
    if not notes:
        lines.append("- No Forge notes captured for this local day.")
    markdown = "\n".join(lines) + "\n"
    if len(markdown.encode("utf-8")) > 5 * 1024 * 1024:
        raise ValueError("ledger exceeds 5 MiB")
    with connection:
        next_version = connection.execute(
            "SELECT COALESCE(MAX(version),0)+1 FROM daily_ledgers WHERE local_date=?", (date,)
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO daily_ledgers(local_date,version,source_digest,created_at,markdown) "
            "VALUES(?,?,?,?,?)", (date, next_version, source_digest, now_utc(), markdown),
        )
    return {"date": date, "version": next_version, "reused": False,
            "archive_events": len(archive), "forge_notes": len(notes)}


def ledger_on(connection, date):
    datetime.strptime(date, "%Y-%m-%d")
    row = connection.execute(
        "SELECT version,source_digest,created_at,markdown FROM daily_ledgers "
        "WHERE local_date=? ORDER BY version DESC LIMIT 1", (date,)
    ).fetchone()
    if row is None:
        raise ValueError(f"no ledger for {date}")
    return {"date": date, "version": row[0], "source_digest": row[1],
            "created_at": row[2], "markdown": row[3]}


def source_record(connection, kind, key, digest):
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("sha256 must be 64 lowercase hex characters")
    if kind == "archive":
        if not re.fullmatch(r"[1-9][0-9]*", key):
            raise ValueError("archive key must be a positive record ID")
        row = connection.execute(
            "SELECT r.source_path,r.first_line,r.line_sha256,s.raw_bytes,s.file_sha256 "
            "FROM raw_records r JOIN file_snapshots s ON s.snapshot_id=r.first_snapshot_id "
            "WHERE r.record_id=? AND r.line_sha256=?", (int(key), digest),
        ).fetchone()
        if row is None:
            raise ValueError("source record not found")
        line = row[3].splitlines(keepends=True)[row[1] - 1]
        if hashlib.sha256(line).hexdigest() != digest:
            raise ValueError("archive source hash mismatch")
        return {"kind": "archive", "record_id": int(key), "source_path": row[0],
                "line_number": row[1], "sha256": digest, "file_sha256": row[4],
                "raw_line_base64": base64.b64encode(line).decode("ascii")}
    if kind == "forge":
        if not key or len(key) > 500:
            raise ValueError("invalid Forge source key")
        row = connection.execute(
            "SELECT f.raw_json,e.sha256 FROM forge_records f "
            "JOIN forge_exports e ON e.export_id=f.first_export_id "
            "WHERE f.stable_key=? AND f.content_sha256=?", (key, digest),
        ).fetchone()
        if row is None:
            raise ValueError("source record not found")
        raw = json.loads(row[0])
        canonical = json.dumps(raw, ensure_ascii=False, sort_keys=True,
                               separators=(",", ":")).encode("utf-8")
        if hashlib.sha256(canonical).hexdigest() != digest:
            raise ValueError("Forge source hash mismatch")
        return {"kind": "forge", "stable_key": key, "sha256": digest,
                "export_sha256": row[1], "record": raw}
    raise ValueError("source kind must be archive or forge")


def status(connection):
    captures = [value for value in (
        connection.execute("SELECT MAX(captured_at) FROM file_snapshots").fetchone()[0],
        connection.execute("SELECT MAX(captured_at) FROM forge_exports").fetchone()[0],
    ) if value is not None]
    return {
        "snapshots": connection.execute("SELECT COUNT(*) FROM file_snapshots").fetchone()[0],
        "raw_records": connection.execute("SELECT COUNT(*) FROM raw_records").fetchone()[0],
        "events": connection.execute("SELECT COUNT(*) FROM events").fetchone()[0],
        "forge_exports": connection.execute("SELECT COUNT(*) FROM forge_exports").fetchone()[0],
        "forge_records": connection.execute("SELECT COUNT(*) FROM forge_records").fetchone()[0],
        "ledgers": connection.execute("SELECT COUNT(*) FROM daily_ledgers").fetchone()[0],
        "mysticism": connection.execute("SELECT COUNT(*) FROM mysticism").fetchone()[0],
        "memories": connection.execute("SELECT COUNT(*) FROM memories").fetchone()[0],
        "last_capture_utc": max(captures, default=None),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init")
    importer = sub.add_parser("import-archive")
    importer.add_argument("--archive-root", type=Path, default=DEFAULT_ARCHIVE)
    query = sub.add_parser("events-on")
    query.add_argument("date")
    query.add_argument("--limit", type=int, default=100)
    query.add_argument("--offset", type=int, default=0)
    search = sub.add_parser("find")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=100)
    search.add_argument("--offset", type=int, default=0)
    notes_query = sub.add_parser("forge-notes-on")
    notes_query.add_argument("date")
    notes_query.add_argument("--project")
    notes_query.add_argument("--actor")
    notes_query.add_argument("--limit", type=int, default=100)
    notes_query.add_argument("--offset", type=int, default=0)
    forge = sub.add_parser("capture-forge")
    forge.add_argument("--since", default="1970-01-01T00:00:00+00:00")
    build = sub.add_parser("build-ledger")
    build.add_argument("date")
    ledger = sub.add_parser("ledger")
    ledger.add_argument("date")
    source = sub.add_parser("source-record")
    source.add_argument("kind", choices=("archive", "forge"))
    source.add_argument("key")
    source.add_argument("sha256")
    sub.add_parser("status")
    memory_add = sub.add_parser("memory-add", help="read an authored memory from stdin")
    memory_add.add_argument("--date", required=True)
    memory_add.add_argument("--title", required=True)
    memory_add.add_argument("--wall", action="store_true", help="allow this memory on the status screen")
    memory_add.add_argument("--operations", action="store_true", help="a sweep, capture or job state: goes to the operations log")
    memory_list = sub.add_parser("memory-list")
    memory_list.add_argument("--wall-only", action="store_true")
    memory_list.add_argument("--limit", type=int, default=20)
    memory_list.add_argument("--operations", action="store_true", help="the operations log instead of the memories")
    memory_mark = sub.add_parser("memory-mark", help="mark entries as operations, or back as memories")
    memory_mark.add_argument("kind", choices=("operations", "memory"))
    memory_mark.add_argument("ids", type=int, nargs="+")
    memory_import = sub.add_parser("import-memory-reports", help="copy legacy daily Markdown reports into the DB")
    memory_import.add_argument("--directory", type=Path, default=NOOBIA / "argus/history")
    args = parser.parse_args(argv)
    try:
        if args.command in ("events-on", "find") and not 1 <= args.limit <= 1000:
            raise ValueError("limit must be 1..1000")
        if args.command == "forge-notes-on" and not 1 <= args.limit <= 1000:
            raise ValueError("limit must be 1..1000")
        if args.command in ("events-on", "find", "forge-notes-on") and not 0 <= args.offset <= 1_000_000:
            raise ValueError("offset must be 0..1000000")
        with closing(connect(args.db)) as connection, connection:
            if args.command == "init":
                result = {"db": str(args.db), "schema": 4}
            elif args.command == "import-archive":
                result = import_archive(connection, args.archive_root)
            elif args.command == "events-on":
                result = events_on(connection, args.date, args.limit, args.offset)
            elif args.command == "find":
                result = find_events(connection, args.query, args.limit, args.offset)
            elif args.command == "forge-notes-on":
                notes = forge_notes_on(connection, args.date)
                result = [note for note in notes
                          if (args.project is None or note["project"] == args.project)
                          and (args.actor is None or note["actor"] == args.actor)]
                result = result[args.offset:args.offset + args.limit]
            elif args.command == "capture-forge":
                result = capture_forge(connection, sys.stdin.buffer.read(MAX_FEED_BYTES + 1), args.since)
            elif args.command == "build-ledger":
                result = build_ledger(connection, args.date)
            elif args.command == "ledger":
                result = ledger_on(connection, args.date)
            elif args.command == "source-record":
                result = source_record(connection, args.kind, args.key, args.sha256)
            elif args.command == "memory-add":
                raw = sys.stdin.buffer.read(100_001)
                if len(raw) > 100_000:
                    raise ValueError("memory body exceeds 100000 bytes")
                result = add_memory(connection, args.date, args.title, raw.decode("utf-8"), wall=args.wall)
                if args.operations:
                    mark_memories(connection, [result["id"]], "operations")
            elif args.command == "memory-list":
                result = list_memories(connection, wall_only=args.wall_only, limit=args.limit,
                                       operations=args.operations)
            elif args.command == "memory-mark":
                result = mark_memories(connection, args.ids, args.kind)
            elif args.command == "import-memory-reports":
                result = import_memory_reports(connection, args.directory)
            else:
                result = status(connection)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"argus-history: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
