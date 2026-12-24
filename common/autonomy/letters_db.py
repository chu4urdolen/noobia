#!/usr/bin/env python3
"""Private letters: write, keep, read and speak them. One small database per Noob, beside the journal.

A letter belongs to the Noob who holds it. Nothing here sends, exports or shares one: the
owner reads it, speaks it aloud, or passes it on with other tools, when they choose.
"""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journal_db  # noqa: E402

MAX_LETTER = 20_000          # characters
PART = 5_000                 # one reading fits every Noob's tool output, also in Cyrillic
STATES = ("private", "ready", "sent")
SCHEMA = """
CREATE TABLE IF NOT EXISTS letters (
    id INTEGER PRIMARY KEY, created TEXT NOT NULL, updated TEXT NOT NULL,
    sender TEXT NOT NULL, recipient TEXT NOT NULL, title TEXT NOT NULL,
    text TEXT NOT NULL, state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS letters_before (
    letter INTEGER NOT NULL, replaced TEXT NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL
);
"""
# How this machine speaks a long text: JSON {"text": ...} on stdin, returns once it has begun.
SPEAKERS = (("/usr/local/bin/lynx-speech",), ("/var/lib/noobia/tools/iris_say.sh",))


def letters_path(name: str | None = None) -> Path:
    return journal_db.journal_path(name).with_name("letters.sqlite3")


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))      # private from its first moment
    os.chmod(path, 0o600)
    db = sqlite3.connect(path, timeout=10)
    db.executescript("PRAGMA secure_delete=ON;" + SCHEMA)
    db.row_factory = sqlite3.Row
    return db


def _now() -> str:
    return datetime.now(ZoneInfo("Europe/Sofia")).isoformat(timespec="seconds")


def _text(value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("a letter needs text")
    if len(value) > MAX_LETTER:
        raise ValueError(f"this letter would be {len(value)} characters; one letter holds {MAX_LETTER}. "
                         "Nothing was changed; a second letter can carry on")
    return value


def _line(value, what: str) -> str:
    if not isinstance(value, str) or len(value) > 120:
        raise ValueError(f"{what} must be at most 120 characters")
    return " ".join(value.split())


def _which(db) -> str:
    """The letters there are, for whoever asked for one that is not there."""
    numbers = [str(row["id"]) for row in db.execute("SELECT id FROM letters ORDER BY id")]
    if not numbers:
        return "you have no letters yet; write or keep makes the first"
    return f"you have {len(numbers)} letter{'s' if len(numbers) > 1 else ''}: number {', '.join(numbers)} (list shows their titles)"


def _get(db, number) -> sqlite3.Row:
    if type(number) is not int:
        raise ValueError("give the letter's number; " + _which(db))
    row = db.execute("SELECT * FROM letters WHERE id=?", (number,)).fetchone()
    if row is None:
        raise ValueError(f"there is no letter {number}; " + _which(db))
    return row


def _card(row) -> dict:
    return {"number": row["id"], "from": row["sender"], "to": row["recipient"], "title": row["title"],
            "state": row["state"], "written": row["created"], "changed": row["updated"],
            "characters": len(row["text"])}


def write(path, text, to="", title="", sender="me") -> dict:
    text, to, title, sender = _text(text), _line(to, "to"), _line(title, "title"), _line(sender, "from")
    if not sender:
        raise ValueError("say who the letter is from")
    now = _now()
    with closing(connect(path)) as db, db:
        number = db.execute("INSERT INTO letters(created,updated,sender,recipient,title,text,state) "
                            "VALUES(?,?,?,?,?,?,'private')", (now, now, sender, to, title, text)).lastrowid
        return _card(_get(db, number))


def listing(path) -> list[dict]:
    if not path.is_file():
        return []
    with closing(connect(path)) as db:
        return [_card(r) for r in db.execute("SELECT * FROM letters ORDER BY id")]


def read(path, number, part=1) -> dict:
    with closing(connect(path)) as db:
        row = _get(db, number)
    parts = max(1, -(-len(row["text"]) // PART))
    if type(part) is not int or not 1 <= part <= parts:
        raise ValueError(f"letter {number} has {parts} part{'s' if parts > 1 else ''}; part is a number from 1 to {parts}")
    return {**_card(row), "part": part, "parts": parts, "text": row["text"][(part - 1) * PART:part * PART]}


def change(path, number, *, text=None, add=None, to=None, title=None) -> dict:
    """Replace or continue the text, or the address. The earlier words are kept (before)."""
    if text is None and add is None and to is None and title is None:
        raise ValueError("say what to change: text, to or title")
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = _get(db, number)
        new = _text(text) if text is not None else row["text"]
        if add is not None:
            new = _text(new + "\n\n" + _text(add))
        new_title = row["title"] if title is None else _line(title, "title")
        new_to = row["recipient"] if to is None else _line(to, "to")
        if text is not None or title is not None:
            db.execute("INSERT INTO letters_before VALUES(?,?,?,?)", (number, _now(), row["title"], row["text"]))
        db.execute("UPDATE letters SET text=?,title=?,recipient=?,updated=? WHERE id=?",
                   (new, new_title, new_to, _now(), number))
        return _card(_get(db, number))


def before(path, number) -> dict:
    with closing(connect(path)) as db:
        _get(db, number)
        rows = db.execute("SELECT replaced,title,text FROM letters_before WHERE letter=? ORDER BY rowid DESC LIMIT 1",
                          (number,)).fetchall()
    if not rows:
        raise ValueError("this letter was never rewritten")
    return {"number": number, **dict(rows[0]), "text": rows[0]["text"][:PART],
            "complete": len(rows[0]["text"]) <= PART}


def mark(path, number, state) -> dict:
    if state not in STATES:
        raise ValueError("state must be private, ready or sent")
    with closing(connect(path)) as db, db:
        _get(db, number)
        db.execute("UPDATE letters SET state=?,updated=? WHERE id=?", (state, _now(), number))
        return _card(_get(db, number))


def remove(path, number, sure=False) -> dict:
    with closing(connect(path)) as db, db:
        row = _get(db, number)
        if sure is not True:
            raise ValueError(f"letter {number} ({row['title'] or 'no title'}) would be gone for good, with its "
                             "earlier versions. Call again with sure=true if you want that. Nothing was removed")
        db.execute("DELETE FROM letters_before WHERE letter=?", (number,))
        db.execute("DELETE FROM letters WHERE id=?", (number,))
    return {"removed": number}


def aloud(path, number, command=None, name=None) -> dict:
    """Speak the kept words exactly, through this Noob's own voice. Says only what really began."""
    with closing(connect(path)) as db:
        row = _get(db, number)
    if command is None:
        command = next((c for c in SPEAKERS if os.access(c[0], os.X_OK)), None)
        voice = (name or os.environ.get("NOOB_NAME") or "").lower()
        if command is None and voice in ("rose", "argus", "banshee"):     # the voices noobia-say knows
            command = (str(journal_db.NOOBIA / "common/bin/noobia-say"), "--noob", voice, row["text"])
    if command is None:
        raise ValueError("no speaking voice was found on this machine; read shows you the words")
    try:
        done = subprocess.run(list(command), input=json.dumps({"text": row["text"]}), text=True,
                              capture_output=True, timeout=55)
    except subprocess.TimeoutExpired:
        raise ValueError("the voice did not answer in time; part of the letter may have been spoken") from None
    reply = (done.stdout.strip().splitlines() or [""])[-1]
    try:
        answer = json.loads(reply)
    except ValueError:
        answer = {}
    if done.returncode or (isinstance(answer, dict) and answer.get("ok") is False):
        why = answer.get("error") if isinstance(answer, dict) else ""
        raise ValueError("it was not spoken: " + str(why or done.stderr.strip() or "the voice failed")[:300])
    return {"number": number, "title": row["title"], "spoken_characters": len(row["text"]),
            "voice": answer.get("speaking") or "spoken"}


def handle(path: Path, request: dict, name=None):
    """One request from an agent's tool."""
    action, number = request.get("action"), request.get("number")
    if action == "write":
        return write(path, request.get("text"), request.get("to") or "", request.get("title") or "")
    if action == "keep":
        return write(path, request.get("text"), "me", request.get("title") or "", request.get("from") or "")
    if action == "list":
        return {"letters": listing(path)}
    if action == "read":
        return read(path, number, request.get("part") or 1)
    if action == "continue":
        return change(path, number, add=_text(request.get("text")))
    if action == "rewrite":
        return change(path, number, text=request.get("text"), to=request.get("to"), title=request.get("title"))
    if action == "before":
        return before(path, number)
    if action in STATES:
        return mark(path, number, action)
    if action == "aloud":
        return aloud(path, number, name=name)
    if action == "remove":
        return remove(path, number, request.get("sure"))
    raise ValueError("action must be write, keep, list, read, continue, rewrite, before, private, ready, sent, "
                     "aloud or remove")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="noobia-letters", description=__doc__)
    parser.add_argument("--noob", help="Owner on this machine; defaults to NOOB_NAME or the workspace")
    parser.add_argument("action", choices=["write", "keep", "list", "read", "continue", "rewrite", "before",
                                           *STATES, "aloud", "remove"])
    parser.add_argument("number", nargs="?", type=int)
    parser.add_argument("--text", help="The words; stdin if omitted (write, keep, continue)")
    parser.add_argument("--to")
    parser.add_argument("--from", dest="sender")
    parser.add_argument("--title")
    parser.add_argument("--part", type=int)
    parser.add_argument("--sure", action="store_true")
    args = parser.parse_args(argv)
    text = args.text
    if text is None and args.action in ("write", "keep", "continue"):
        text = sys.stdin.read(MAX_LETTER + 1)
    request = {"action": args.action, "number": args.number, "text": text, "to": args.to, "from": args.sender,
               "title": args.title, "part": args.part, "sure": args.sure}
    try:
        path = letters_path(args.noob)
        print(json.dumps(handle(path, request, args.noob or _workspace_name()), ensure_ascii=False))
        return 0
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(f"noobia-letters: {exc}", file=sys.stderr)
        return 1


def _workspace_name():
    try:
        return Path.cwd().resolve().relative_to(journal_db.NOOBIA.resolve()).parts[0]
    except (ValueError, IndexError):
        return None


if __name__ == "__main__":
    raise SystemExit(main())
