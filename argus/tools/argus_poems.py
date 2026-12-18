#!/usr/bin/env python3
"""Argus's book of poems: the finished poems of Noobia's poem relay, in their own private database.

  argus_poems.py add --title T [--number N] < the whole poem, every name beside its lines
  argus_poems.py list | show ID
A poem is never changed or deleted; a better copy is a new entry. Every answer is one JSON object.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys

DEFAULT_DB = Path(os.environ.get("NOOBIA", "/noobia")) / "argus/private/poems.sqlite3"
SCHEMA = """
CREATE TABLE IF NOT EXISTS poems (id INTEGER PRIMARY KEY, number INTEGER, title TEXT NOT NULL, body TEXT NOT NULL, kept_at TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS poems_keep BEFORE UPDATE ON poems BEGIN SELECT RAISE(ABORT, 'a poem is never changed: add a new entry'); END;
CREATE TRIGGER IF NOT EXISTS poems_stay BEFORE DELETE ON poems BEGIN SELECT RAISE(ABORT, 'a poem is never deleted'); END;
"""


def connect(path):
    if path.is_symlink():
        raise ValueError(f"database path is a symlink: {path}")
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if not path.exists():
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    sub = p.add_subparsers(dest="action", required=True)
    add = sub.add_parser("add")
    add.add_argument("--title", required=True)
    add.add_argument("--number", type=int, help="the relay's poem number")
    sub.add_parser("list")
    sub.add_parser("show").add_argument("id", type=int)
    a = p.parse_args(argv)
    try:
        with closing(connect(a.db)) as db, db:
            if a.action == "add":
                title, body = a.title.strip(), sys.stdin.read().strip()
                if not title or len(title) > 200 or not body or len(body) > 20_000:
                    raise ValueError("a poem needs a title (1..200 characters) and a text on standard input (1..20000)")
                result = {"id": db.execute("INSERT INTO poems(number,title,body,kept_at) VALUES(?,?,?,?)", (
                    a.number, title, body, datetime.now(timezone.utc).isoformat(timespec="seconds"))).lastrowid}
            elif a.action == "list":
                result = {"poems": [dict(r) for r in db.execute("SELECT id,number,title,kept_at FROM poems ORDER BY id")]}
            else:
                row = db.execute("SELECT * FROM poems WHERE id=?", (a.id,)).fetchone()
                if not row:
                    raise ValueError(f"there is no poem {a.id}")
                result = dict(row)
        print(json.dumps({"ok": True, **result}, ensure_ascii=False))
        return 0
    except (OSError, ValueError, sqlite3.Error) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
