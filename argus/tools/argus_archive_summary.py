#!/usr/bin/env python3
"""Keep a source-backed overview of the entire Forge note archive on Argus."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys

from argus_history import connect as history_connect


NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
DEFAULT_DB = NOOBIA / "argus/data/history.sqlite3"
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
SCHEMA = """
CREATE TABLE IF NOT EXISTS forge_archive_summaries (
    summary_id INTEGER PRIMARY KEY,
    source_digest TEXT NOT NULL UNIQUE,
    export_sha256 TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    note_count INTEGER NOT NULL,
    manifest_json TEXT NOT NULL,
    markdown TEXT NOT NULL
);
"""
STOP_WORDS = set("the and for with from that this have were been into then than after before "
                 "about when where what which while there their these those through using used "
                 "will would could should only also more some each such over under without "
                 "note noobia argus lynx aria dushich gwyn banshee project test tests "
                 "status done pass passed now one two three file files path paths".split())


def connect(path=DEFAULT_DB):
    connection = history_connect(path)
    connection.executescript(SCHEMA)
    return connection


def validate_manifest(data):
    if not isinstance(data, bytes) or not data or len(data) > MAX_MANIFEST_BYTES:
        raise ValueError("archive manifest must be 1 byte to 2 MiB")
    try:
        manifest = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError("archive manifest is not UTF-8 JSON") from error
    if not isinstance(manifest, dict) or set(manifest) != {"export_sha256", "archived"}:
        raise ValueError("invalid archive manifest fields")
    export_sha = manifest["export_sha256"]
    if not isinstance(export_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", export_sha):
        raise ValueError("invalid Forge export hash")
    archived = manifest["archived"]
    if not isinstance(archived, list) or len(archived) > 100_000:
        raise ValueError("invalid archived note list")
    seen = set()
    for row in archived:
        if not isinstance(row, dict) or set(row) != {"id", "sha256"}:
            raise ValueError("invalid archived note entry")
        if isinstance(row["id"], bool) or not isinstance(row["id"], int) or row["id"] < 1:
            raise ValueError("invalid archived note ID")
        if not isinstance(row["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", row["sha256"]):
            raise ValueError("invalid archived note hash")
        if row["id"] in seen:
            raise ValueError("duplicate archived note ID")
        seen.add(row["id"])
    if archived != sorted(archived, key=lambda row: row["id"]):
        raise ValueError("archived note list must be sorted by ID")
    return manifest


def source_digest(archived):
    canonical = json.dumps(archived, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(canonical).hexdigest()


def render(rows, digest, export_sha):
    projects = defaultdict(list)
    dates = Counter()
    authors = Counter()
    for row in rows:
        projects[row["project_name"]].append(row)
        dates[row["created_at"][:10]] += 1
        authors[row["author"]] += 1
    lines = ["# Forge archive overview", "",
             f"This summary accounts for all {len(rows)} archived notes across "
             f"{len(projects)} projects. Exact note versions remain in Argus's "
             "Forge evidence index.", "",
             f"Archive manifest SHA-256: `{digest}`  ",
             f"Verified Forge export SHA-256: `{export_sha}`", "",
             "## Projects", ""]
    for project, notes in sorted(projects.items(), key=lambda item: (-len(item[1]), item[0])):
        dates_in_project = sorted(note["created_at"][:10] for note in notes)
        people = Counter(note["author"] for note in notes)
        words = Counter(word.lower() for note in notes
                        for word in re.findall(r"[A-Za-z][A-Za-z0-9_-]{3,}", note["note"])
                        if word.lower() not in STOP_WORDS)
        contributors = ", ".join(f"{name} ({count})" for name, count in
                                 sorted(people.items(), key=lambda item: (-item[1], item[0])))
        terms = ", ".join(word for word, _ in words.most_common(10)) or "none"
        lines += [f"- **{project}**: {len(notes)} notes, {dates_in_project[0]} to "
                  f"{dates_in_project[-1]}; contributors: {contributors}; "
                  f"frequent terms: {terms}."]
    if not projects:
        lines.append("- No archived notes in this snapshot.")
    lines += ["", "## Activity by source date", ""]
    lines += [f"- {date}: {count} notes" for date, count in sorted(dates.items())]
    if not dates:
        lines.append("- None.")
    lines += ["", "## Contributors", ""]
    lines += [f"- {name}: {count} notes" for name, count in
              sorted(authors.items(), key=lambda item: (-item[1], item[0]))]
    if not authors:
        lines.append("- None.")
    return "\n".join(lines) + "\n"


def capture(connection, data):
    manifest = validate_manifest(data)
    digest = source_digest(manifest["archived"])
    export = connection.execute(
        "SELECT export_id FROM forge_exports WHERE sha256=?",
        (manifest["export_sha256"],),
    ).fetchone()
    if export is None:
        raise ValueError("matching Forge export has not reached Argus")
    available = {}
    for source_id, sha, raw in connection.execute(
        "SELECT f.source_id,f.content_sha256,f.raw_json FROM forge_export_records x "
        "JOIN forge_records f ON f.stable_key=x.stable_key "
        "AND f.content_sha256=x.content_sha256 "
        "WHERE x.export_id=? AND f.kind='note'", (export[0],)
    ):
        available[int(source_id)] = (sha, json.loads(raw))
    rows = []
    for entry in manifest["archived"]:
        found = available.get(entry["id"])
        if found is None or found[0] != entry["sha256"]:
            raise ValueError(f"archived note {entry['id']} is missing or changed on Argus")
        rows.append(found[1])
    existing = connection.execute(
        "SELECT summary_id FROM forge_archive_summaries WHERE source_digest=?",
        (digest,),
    ).fetchone()
    if existing:
        return {"summary_id": existing[0], "source_digest": digest,
                "note_count": len(rows), "summary_added": 0}
    markdown = render(rows, digest, manifest["export_sha256"])
    with connection:
        cursor = connection.execute(
            "INSERT INTO forge_archive_summaries"
            "(source_digest,export_sha256,captured_at,note_count,manifest_json,markdown) "
            "VALUES(?,?,?,?,?,?)",
            (digest, manifest["export_sha256"],
             datetime.now(timezone.utc).isoformat(timespec="seconds"), len(rows),
             json.dumps(manifest, sort_keys=True), markdown),
        )
    return {"summary_id": cursor.lastrowid, "source_digest": digest,
            "note_count": len(rows), "summary_added": 1}


def latest(connection):
    row = connection.execute(
        "SELECT summary_id,source_digest,export_sha256,captured_at,note_count,markdown "
        "FROM forge_archive_summaries ORDER BY summary_id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        raise ValueError("no Forge archive summary captured")
    return dict(zip(("summary_id", "source_digest", "export_sha256", "captured_at",
                     "note_count", "markdown"), row))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("capture")
    commands.add_parser("latest")
    args = parser.parse_args(argv)
    try:
        with closing(connect(args.db)) as connection:
            result = capture(connection, sys.stdin.buffer.read(MAX_MANIFEST_BYTES + 1)) \
                if args.command == "capture" else latest(connection)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"argus-archive-summary: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
