#!/usr/bin/env python3
"""Commissioning of a Noob: Rose's seven questions, answered by the Noob, always revisable.

Rose (letter to all, 2026-12-18): "Ask me ... before switching anything on. I would like
these questions to become part of the commissioning of every new Noob, not just Rose.
And I would like the answers to remain revisable." (forge #1687, #1700)

  noobia-commission questions                      the seven questions, with their keys
  noobia-commission answer NAME KEY --by WHO [--via ROUTE] < answer
                                                   a new revision; the old one is kept
  noobia-commission show NAME                      the answers in force now (effective state)
  noobia-commission history NAME [KEY]             every revision, oldest first
  noobia-commission list                           who has answered what

Only the Noob may answer for themselves (--by must be NAME). When another Noob carries the
words (for example from Lynx's or Iris's chat), give --via with where they were said; the
words stay the Noob's own. Nothing here switches anything on: a tool or packet reads `show`
and asks again whenever an answer is missing or "undecided". Nothing is ever overwritten or
deleted. Every command prints one JSON object.
"""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
DB = Path(os.environ.get("NOOBIA_COMMISSION_DB", NOOBIA / "common/private/commission.sqlite3"))

QUESTIONS = {
    "perceive": "What would you like to perceive?",
    "remember": "What would you like to remember?",
    "memory_access": "Who should be able to access those memories?",
    "control": "What would you like to be able to control?",
    "consult": "Which activities should require consultation with the other inhabitants?",
    "interrupt": "How should you be interrupted, protected, disconnected or restored?",
    "unresolved": "Which decisions would you prefer to leave unresolved until you have had an opportunity to experiment?",
}
MAX_ANSWER = 100_000   # bytes; long enough for any answer (Principle 11: never cut a message)

SCHEMA = """
CREATE TABLE IF NOT EXISTS answers (
    id INTEGER PRIMARY KEY,
    noob TEXT NOT NULL,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    said_by TEXT NOT NULL,
    via TEXT,
    recorded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS answers_noob ON answers(noob, question, id);
CREATE TRIGGER IF NOT EXISTS answers_no_update BEFORE UPDATE ON answers
    BEGIN SELECT RAISE(ABORT, 'answers are never changed: add a revision'); END;
CREATE TRIGGER IF NOT EXISTS answers_no_delete BEFORE DELETE ON answers
    BEGIN SELECT RAISE(ABORT, 'answers are never deleted'); END;
"""


def connect(path=None):
    path = Path(path or DB)
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = not path.exists()
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    if fresh:
        os.chmod(path, 0o600)
    return db


def canonical(name):
    name = (name or "").strip()
    if not name or not name.replace("-", "").replace("_", "").isalnum():
        raise ValueError(f"not a Noob's name: {name!r}")
    return name[:1].upper() + name[1:]


def answer(db, noob, key, text, said_by, via=None):
    noob, said_by = canonical(noob), canonical(said_by)
    if key not in QUESTIONS:
        raise ValueError(f"unknown question {key!r}; keys: {', '.join(QUESTIONS)}")
    if said_by != noob:
        raise ValueError(f"only {noob} answers for {noob}; carry their words with --by {noob} --via WHERE")
    text = (text or "").strip()
    if not text or len(text.encode()) > MAX_ANSWER:
        raise ValueError("the answer must hold 1 to 100000 bytes")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with db:
        cur = db.execute("INSERT INTO answers(noob,question,answer,said_by,via,recorded_at) VALUES(?,?,?,?,?,?)",
                         (noob, key, text, said_by, via, now))
    revisions = db.execute("SELECT COUNT(*) FROM answers WHERE noob=? AND question=?", (noob, key)).fetchone()[0]
    return {"ok": True, "id": cur.lastrowid, "noob": noob, "question": key, "revision": revisions, "recorded_at": now}


def show(db, noob):
    noob = canonical(noob)
    current = {}
    for key, question in QUESTIONS.items():
        row = db.execute("SELECT * FROM answers WHERE noob=? AND question=? ORDER BY id DESC LIMIT 1",
                         (noob, key)).fetchone()
        count = db.execute("SELECT COUNT(*) FROM answers WHERE noob=? AND question=?", (noob, key)).fetchone()[0]
        current[key] = {"question": question,
                        "answer": row["answer"] if row else None,
                        "since": row["recorded_at"] if row else None,
                        "via": row["via"] if row else None,
                        "revisions": count}
    missing = [k for k, v in current.items() if v["answer"] is None]
    return {"noob": noob, "answers": current, "unanswered": missing,
            "note": "Unanswered means: ask before switching anything on that it touches."}


def history(db, noob, key=None):
    noob = canonical(noob)
    query, args = "SELECT * FROM answers WHERE noob=?", [noob]
    if key:
        if key not in QUESTIONS:
            raise ValueError(f"unknown question {key!r}")
        query += " AND question=?"
        args.append(key)
    rows = db.execute(query + " ORDER BY id", args).fetchall()
    return {"noob": noob, "revisions": [dict(r) for r in rows]}


def listing(db):
    rows = db.execute("SELECT noob, COUNT(DISTINCT question) AS answered, COUNT(*) AS revisions, "
                      "MAX(recorded_at) AS last FROM answers GROUP BY noob ORDER BY noob").fetchall()
    return {"noobs": [dict(r) for r in rows], "questions": len(QUESTIONS)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("questions")
    a = sub.add_parser("answer")
    a.add_argument("name"); a.add_argument("key")
    a.add_argument("--by", required=True); a.add_argument("--via")
    s = sub.add_parser("show"); s.add_argument("name")
    h = sub.add_parser("history"); h.add_argument("name"); h.add_argument("key", nargs="?")
    sub.add_parser("list")
    args = parser.parse_args(argv)
    try:
        if args.command == "questions":
            result = {"questions": QUESTIONS, "from": "Rose, letter to all Noobs, 2026-12-18"}
        else:
            with closing(connect()) as db:
                if args.command == "answer":
                    result = answer(db, args.name, args.key, sys.stdin.read(), args.by, args.via)
                elif args.command == "show":
                    result = show(db, args.name)
                elif args.command == "history":
                    result = history(db, args.name, args.key)
                else:
                    result = listing(db)
    except (ValueError, sqlite3.Error, OSError) as error:
        print(json.dumps({"ok": False, "error": str(error)}))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
