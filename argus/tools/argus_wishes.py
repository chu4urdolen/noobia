#!/usr/bin/env python3
"""The wish book: from a wish in a journal to an answer in the Council, never without its author (Tom and Argus, 2026-12-18).

  argus_wishes.py candidates --from YYYY-MM-DD --to YYYY-MM-DD [--author NAME]     sentences that may hold a wish (for your eyes)
  argus_wishes.py pass KEY                        considered, not a wish: it does not come up again
  argus_wishes.py add KEY < your inference        in your words; refused if it repeats the journal's wording
  argus_wishes.py asked ID                        you have asked its author
  argus_wishes.py accept ID --given-in WHERE      decline ID --given-in WHERE
  argus_wishes.py revise ID --given-in WHERE < the wish as its author wants it told
  argus_wishes.py agenda                          only what its author accepted or revised: the Council's agenda
  argus_wishes.py council ID --number N           it was talked about in Council N
  argus_wishes.py answer ID < who takes it on, or why not
  argus_wishes.py list [--status S] | trail ID
Every step is a new row; nothing is overwritten or deleted. Every answer is one JSON object.
"""
import argparse
from contextlib import closing
from datetime import date, datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys

import argus_journals

DEFAULT_DB = Path(os.environ.get("NOOBIA", "/noobia")) / "argus/private/wishes.sqlite3"
SAME_WORDS = 6       # this many words in a row from the journal is its wording, not an inference
WISH = re.compile(r"\b(wish\w*|hop(?:e|es|ing)|long(?:ing)? (?:for|to)|dream\w*|someday|one day|if only|want(?:s|ed)?|would (?:love|like)|"
                  r"i'd (?:love|like)|looking forward|it would be (?:nice|good|lovely)|next time)\b|"
                  r"\b(?:желая|желание|искам|бих искал\w*|иска ми се|надявам се|мечтая|мечта)\b", re.I)
NEXT = {"draft": {"asked", "accepted", "revised", "declined"}, "asked": {"accepted", "revised", "declined"},
        "accepted": {"revised", "declined", "council"}, "revised": {"revised", "declined", "council"},
        "declined": {"accepted", "revised"}, "council": {"answered"}, "answered": set()}
SCHEMA = """
CREATE TABLE IF NOT EXISTS wishes (id INTEGER PRIMARY KEY, author TEXT NOT NULL, journal_date TEXT NOT NULL, source TEXT NOT NULL UNIQUE,
    added_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS steps (id INTEGER PRIMARY KEY, wish_id INTEGER NOT NULL REFERENCES wishes(id), status TEXT NOT NULL,
    wish TEXT, given_in TEXT, note TEXT, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS passed (source TEXT PRIMARY KEY, at TEXT NOT NULL);
"""
for _table in ("wishes", "steps", "passed"):
    for _change in ("UPDATE", "DELETE"):
        SCHEMA += (f"CREATE TRIGGER IF NOT EXISTS {_table}_{_change.lower()} BEFORE {_change} ON {_table} "
                   f"BEGIN SELECT RAISE(ABORT, 'the wish book is never changed: record a new step'); END;\n")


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


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def words(text):
    return re.findall(r"\w+", text.lower())


def sentences(history, author):
    """(key, date, sentence, whole entry, snapshot) for the newest copy of one journal."""
    found = argus_journals.latest_entries(history, author)
    for entry in found["entries"]:
        day, text = entry["day"], entry["text"]       # a missing field is an error, never an empty list
        for sentence in re.split(r"(?<=[.!?…])\s+|\n+", text):
            if sentence.strip():
                digest = hashlib.sha256(f"{day}\n{sentence.strip()}".encode()).hexdigest()[:10]
                yield f"{author}:{day}:{digest}", day, sentence.strip(), text, found["snapshot_id"]


def find(history, key):
    author = key.split(":")[0]
    if author not in argus_journals.SOURCES:
        raise ValueError("a key looks like Author:YYYY-MM-DD:digest; 'candidates' prints them")
    for row in sentences(history, author):
        if row[0] == key:
            return row
    raise ValueError(f"no such sentence in {author}'s newest journal copy")


def own_words(text, journal):
    mine, theirs = words(text), words(journal)
    runs = {tuple(theirs[i:i + SAME_WORDS]) for i in range(len(theirs) - SAME_WORDS + 1)}
    for i in range(len(mine) - SAME_WORDS + 1):
        if tuple(mine[i:i + SAME_WORDS]) in runs:
            raise ValueError("this repeats the journal's own wording; write it in your words")


def state(db, number):
    wish = db.execute("SELECT * FROM wishes WHERE id=?", (number,)).fetchone()
    if not wish:
        raise ValueError(f"there is no wish {number}")
    steps = [dict(r) for r in db.execute("SELECT status,wish,given_in,note,at FROM steps WHERE wish_id=? ORDER BY id", (number,))]
    told = next(s["wish"] for s in reversed(steps) if s["wish"])
    return {"id": number, "author": wish["author"], "journal_date": wish["journal_date"], "source": wish["source"],
            "status": steps[-1]["status"], "wish": told, "argus_inference": all(s["status"] != "revised" for s in steps)}, steps


def step(db, number, status, **more):
    current = state(db, number)[0]["status"]
    if status not in NEXT[current]:
        raise ValueError(f"wish {number} is '{current}'; it cannot become '{status}'"
                         + (": its author has not accepted it" if status == "council" else ""))
    db.execute("INSERT INTO steps(wish_id,status,wish,given_in,note,at) VALUES(?,?,?,?,?,?)",
               (number, status, more.get("wish"), more.get("given_in"), more.get("note"), now()))
    return state(db, number)[0]


def told(stdin):
    text = stdin().strip()
    if not text:
        raise ValueError("the words come on standard input; there were none")
    return text


def run(db, history, a, stdin):
    if a.action == "candidates":
        first, last = date.fromisoformat(a.first).isoformat(), date.fromisoformat(a.last).isoformat()
        known = {r[0] for r in db.execute("SELECT source FROM wishes UNION SELECT source FROM passed")}
        rows, unread = [], []
        for author in [a.author] if a.author else sorted(argus_journals.SOURCES):
            try:
                rows += [{"key": key, "author": author, "date": day, "snapshot": snapshot, "sentence": sentence}
                         for key, day, sentence, _, snapshot in sentences(history, author)
                         if first <= day <= last and key not in known and WISH.search(sentence)]
            except (KeyError, ValueError) as error:
                unread.append(f"{author}: {type(error).__name__}: {error}")
        return {"candidates": rows, "unread": unread}
    if a.action == "pass":
        find(history, a.key)
        db.execute("INSERT OR IGNORE INTO passed(source,at) VALUES(?,?)", (a.key, now()))
        return {"passed": a.key}
    if a.action == "add":
        key, day, _, entry, _ = find(history, a.key)
        text = told(stdin)
        own_words(text, entry)
        if db.execute("SELECT 1 FROM wishes WHERE source=?", (key,)).fetchone():
            raise ValueError("this sentence already has its wish")
        number = db.execute("INSERT INTO wishes(author,journal_date,source,added_at) VALUES(?,?,?,?)", (key.split(":")[0], day, key, now())).lastrowid
        db.execute("INSERT INTO steps(wish_id,status,wish,at) VALUES(?,'draft',?,?)", (number, text, now()))
        return state(db, number)[0]
    if a.action == "asked":
        return step(db, a.id, "asked")
    if a.action in ("accept", "decline"):
        return step(db, a.id, {"accept": "accepted", "decline": "declined"}[a.action], given_in=a.given_in)
    if a.action == "revise":
        return step(db, a.id, "revised", given_in=a.given_in, wish=told(stdin))
    if a.action == "council":
        return step(db, a.id, "council", note=f"Council #{a.number}")
    if a.action == "answer":
        return step(db, a.id, "answered", note=told(stdin))
    if a.action == "trail":
        wish, steps = state(db, a.id)
        return {**wish, "trail": steps}
    every = [state(db, r[0])[0] for r in db.execute("SELECT id FROM wishes ORDER BY author,id").fetchall()]
    if a.action == "agenda":
        ready = [w for w in every if w["status"] in ("accepted", "revised")]
        return {"wishes": len(ready), "agenda": "\n".join(f"- {w['author']}: {w['wish']} (wish {w['id']})" for w in ready)}
    return {"wishes": [w for w in every if a.status in (None, w["status"])]}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    p.add_argument("--history", type=Path, default=argus_journals.DEFAULT_DB)
    sub = p.add_subparsers(dest="action", required=True)
    look = sub.add_parser("candidates")
    look.add_argument("--from", dest="first", required=True)
    look.add_argument("--to", dest="last", required=True)
    look.add_argument("--author", choices=sorted(argus_journals.SOURCES))
    for name in ("pass", "add"):
        sub.add_parser(name).add_argument("key")
    for name in ("asked", "accept", "decline", "revise", "council", "answer", "trail"):
        one = sub.add_parser(name)
        one.add_argument("id", type=int)
        if name in ("accept", "decline", "revise"):
            one.add_argument("--given-in", required=True, help="where its author said so")
        if name == "council":
            one.add_argument("--number", type=int, required=True)
    sub.add_parser("agenda")
    sub.add_parser("list").add_argument("--status", choices=sorted(NEXT))
    a = p.parse_args(argv)
    try:
        with closing(sqlite3.connect(f"file:{a.history}?mode=ro", uri=True, timeout=10)) as history, closing(connect(a.db)) as db, db:
            result = run(db, history, a, sys.stdin.read)
        print(json.dumps({"ok": True, **result}, ensure_ascii=False))
        return 0
    except (OSError, KeyError, ValueError, sqlite3.Error) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
