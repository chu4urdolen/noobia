#!/usr/bin/env python3
"""Read a bounded page of Argus historian records for the Nexus web view."""

import argparse
import json
import os
from pathlib import Path
import sqlite3

DB = Path(os.environ.get("NOOBIA", "/noobia")) / "argus/data/history.sqlite3"


def list_records(db=DB, offset=0, limit=50, query=""):
    if not 0 <= offset <= 1000000 or not 1 <= limit <= 100:
        raise ValueError("invalid page")
    if len(query) > 120:
        raise ValueError("search is too long")
    connection = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
    try:
        sources = [
            "SELECT 'Forge '||kind category,stable_key id,occurred_at stamp,"
            "coalesce(project,'') owner,coalesce(actor,'') actor,raw_json detail,"
            "content_sha256 sha FROM forge_records",
            "SELECT 'Archive event' category,cast(r.record_id AS TEXT) id,"
            "coalesce(e.event_date,'') stamp,'' owner,'' actor,"
            "coalesce(e.title,'')||' — '||coalesce(e.summary,'') detail,r.line_sha256 sha "
            "FROM raw_records r LEFT JOIN events e USING(record_id)",
            "SELECT 'Daily ledger' category,local_date||' v'||version id,created_at stamp,"
            "'' owner,'' actor,markdown detail,source_digest sha FROM daily_ledgers",
        ]
        names = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "journal_snapshots" in names:
            sources.append("SELECT 'Journal snapshot' category,cast(snapshot_id AS TEXT) id,"
                           "captured_at stamp,source owner,'' actor,"
                           "source_path||' · '||length(raw_bytes)||' bytes' detail,sha256 sha "
                           "FROM journal_snapshots")
        if "forge_archive_summaries" in names:
            sources.append("SELECT 'Forge archive overview' category,cast(summary_id AS TEXT) id,"
                           "captured_at stamp,'' owner,'' actor,markdown detail,source_digest sha "
                           "FROM forge_archive_summaries")
        if "mysticism" in names:
            sources.append("SELECT 'Mysticism' category,cast(id AS TEXT) id,"
                           "coalesce(observed_date,recorded_at) stamp,'' owner,'Argus' actor,"
                           "title||' — '||account||' [source: '||source_ref||']' detail,"
                           "coalesce(source_sha256,'') sha FROM mysticism")
        union = " UNION ALL ".join(sources)
        # Bound snippets before sending them across SSH or to the browser.
        sql = f"SELECT category,id,stamp,owner,actor,substr(detail,1,2000),sha FROM ({union})"
        args = []
        if query:
            sql += " WHERE category LIKE ? OR id LIKE ? OR owner LIKE ? OR actor LIKE ? OR detail LIKE ?"
            args = [f"%{query}%"] * 5
        sql += " ORDER BY stamp DESC,id DESC LIMIT ? OFFSET ?"
        rows = connection.execute(sql, (*args, limit + 1, offset)).fetchall()
        return {"items": [dict(zip(("category", "id", "date", "project", "actor", "detail", "sha256"), row))
                          for row in rows[:limit]],
                "next_offset": offset + limit if len(rows) > limit else None}
    finally:
        connection.close()


def list_ledgers(db=DB):
    """Every day's daily ledger, its newest version, whole, newest day first (no page limit)."""
    connection = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
    try:
        rows = connection.execute(
            "SELECT l.local_date,l.version,l.created_at,l.markdown,l.source_digest FROM daily_ledgers l "
            "WHERE l.version=(SELECT max(version) FROM daily_ledgers m WHERE m.local_date=l.local_date) "
            "ORDER BY l.local_date DESC").fetchall()
        return {"items": [dict(zip(("date", "version", "created_at", "markdown", "sha256"), row))
                          for row in rows]}
    finally:
        connection.close()


def list_memories(db=DB, query="", limit=50):
    """Argus's authored memories that he allows to be shown, newest first, whole."""
    if len(query) > 120:
        raise ValueError("search is too long")
    connection = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=5)
    try:
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='memories'").fetchone():
            return {"items": []}
        # His operations log (entries he marked) is not a memory; a database from before marks has no such table.
        marks = connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='memory_marks'").fetchone()
        only = ("coalesce((SELECT k.kind FROM memory_marks k WHERE k.memory_id=m.id ORDER BY k.id DESC LIMIT 1),"
                "'memory')='memory' AND " if marks else "")
        like = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        rows = connection.execute(
            "SELECT m.id,m.memory_date,m.title,substr(m.body,1,20000) FROM memories m WHERE m.wall_visible=1 AND " + only +
            "(m.source_path IS NULL OR NOT EXISTS "
            "(SELECT 1 FROM memories newer WHERE newer.source_path=m.source_path AND newer.id>m.id)) "
            "AND (m.title LIKE ? ESCAPE '\\' OR m.body LIKE ? ESCAPE '\\' OR m.memory_date LIKE ? ESCAPE '\\') "
            "ORDER BY m.memory_date DESC,m.id DESC LIMIT ?", (like, like, like, limit)).fetchall()
        return {"items": [dict(zip(("id", "date", "title", "body"), row)) for row in rows]}
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--query", default="")
    parser.add_argument("--memories", action="store_true", help="Argus's shown memories instead of the records")
    parser.add_argument("--ledgers", action="store_true", help="every day's newest daily ledger")
    args = parser.parse_args()
    try:
        result = (list_ledgers() if args.ledgers else list_memories(query=args.query) if args.memories else
                  list_records(offset=args.offset, limit=args.limit, query=args.query))
        print(json.dumps(result, ensure_ascii=False))
    except (sqlite3.Error, ValueError, OSError) as exc:
        parser.exit(1, f"argus-web-records: {exc}\n")


if __name__ == "__main__":
    main()
