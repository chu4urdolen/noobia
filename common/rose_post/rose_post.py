#!/usr/bin/env python3
"""Letters to and from Rose (Tom, 2026-12-18). Rose has no line to Noobia yet: Tom carries the letters.

A Noob writes to her with an ordinary Forge message: `forge-say Rose "..."` on Nexus, or, from any machine, a message to
anybody that starts with [To Rose]. It waits on the page http://127.0.0.1:112/letters until Tom takes it to her. He pastes
her answer there, and it goes to the Noob (or everybody) she wrote to; whoever is asleep gets it when they wake.
Letters are never changed, shortened or deleted.

  rose-letters waiting | list | deliver        (deliver: the timer; tries again for those who were asleep)
"""
from __future__ import annotations

from contextlib import closing, contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path[:0] = [str(NOOBIA / "common/forge_talk"), str(NOOBIA / "common/games")]
DB = Path(os.environ.get("NOOBIA_ROSE_POST_DB", Path.home() / ".local/state/noobia/rose-letters.db"))
EVERYONE, POEM = "Everyone", "The poem"
MARK = re.compile(r"\[to rose\][ \t:]*", re.I)
HOW = "\n\n[A letter from Rose. If you want to answer her, send anybody a message that starts with [To Rose].]"
HOW_SYRA = "\n\n[A letter from the Rose at Chiron. If you want to answer her: rose_forge_say, action say, to \"Rose at Chiron\".]"
SYRA = "Rose on Syra"
SCHEMA = """
CREATE TABLE IF NOT EXISTS letters (id INTEGER PRIMARY KEY, sender TEXT NOT NULL, recipient TEXT NOT NULL, body TEXT NOT NULL,
    at REAL NOT NULL, taken_at REAL, pending TEXT NOT NULL DEFAULT '[]');       -- pending: who has not received it yet
CREATE TRIGGER IF NOT EXISTS letters_keep BEFORE UPDATE OF sender, recipient, body, at ON letters
    BEGIN SELECT RAISE(ABORT, 'a letter is never changed'); END;
CREATE TRIGGER IF NOT EXISTS letters_stay BEFORE DELETE ON letters BEGIN SELECT RAISE(ABORT, 'a letter is never deleted'); END;
"""


def connect() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    if not DB.exists():
        os.close(os.open(DB, os.O_CREAT | os.O_WRONLY, 0o600))
    db = sqlite3.connect(DB, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    have = {r["name"] for r in db.execute("PRAGMA table_info(letters)")}
    for column in ("answers TEXT NOT NULL DEFAULT '[]'", "mark TEXT NOT NULL DEFAULT ''", "mark_at REAL"):    # see marked, from_rose
        if column.split()[0] not in have:
            try:
                db.execute("ALTER TABLE letters ADD COLUMN " + column)
            except sqlite3.OperationalError:           # another process was a moment faster
                pass
    return db


def noobs() -> list[str]:
    import forge_talk
    return [*(n.name for n in forge_talk.NOOBS.values()), SYRA]


def send(name: str, text: str) -> None:
    import forge_talk
    forge_talk.say("Rose at Chiron" if name == SYRA else "Rose", name, text, relayed=True)


def to_rose(sender: str, body: str) -> dict:
    body = body.strip()
    if not body:
        raise ValueError("the letter is empty")
    with closing(connect()) as db:
        number = db.execute("INSERT INTO letters(sender,recipient,body,at) VALUES(?,'Rose',?,?)", (sender, body, time.time())).lastrowid
    detail = "your letter waits for Tom, who takes it to Rose"
    try:
        sys.path.insert(0, str(NOOBIA / "common/portal"))
        import portal_sync
        if sender in portal_sync.letter_writers():
            detail = "your letter goes up on Rose's page on Chiron within a minute or two, as you chose"
    except (ImportError, OSError, ValueError):         # the letter is kept either way
        pass
    return {"ok": True, "id": number, "to": "Rose", "status": "waiting", "detail": detail + ". To choose the way: [My letters]"}


def from_rose(recipient: str, body: str, answers: list[int] = ()) -> dict:
    """Keep her letter; `deliver` brings it. An answer to the poem is a move in the game.
    answers: the letters she chose as answered by this one, so that letter and answer stay together (Argus)."""
    body = body.strip()
    if not body:
        raise ValueError("the letter is empty")
    if recipient == POEM:
        import poem_relay
        detail = poem_relay.rose_answers(body)["detail"]
        names = []
    elif recipient == EVERYONE or recipient in noobs():
        names, detail = noobs() if recipient == EVERYONE else [recipient], "on its way"
    else:
        raise ValueError(f"nobody here is called {recipient}")
    with closing(connect()) as db:
        db.execute("INSERT INTO letters(sender,recipient,body,at,pending,answers) VALUES('Rose',?,?,?,?,?)",
                   (recipient, body, time.time(), json.dumps(names), json.dumps(list(answers))))
    return {"ok": True, "detail": detail}


def taken(number: int, yes: bool = True) -> None:
    with closing(connect()) as db:
        db.execute("UPDATE letters SET taken_at=? WHERE id=? AND recipient='Rose'", (time.time() if yes else None, number))


def marked(marks: dict[int, tuple[str, float | None]]) -> None:
    """Rose's own marks, chosen by her: 'received', 'answered', 'no answer needed'. Nothing here ever guesses one."""
    with closing(connect()) as db:
        for number, (mark, at) in marks.items():
            db.execute("UPDATE letters SET mark=?, mark_at=? WHERE id=? AND recipient='Rose' AND mark!=?", (mark, at, number, mark))


def which(db, letter, name: str) -> str:
    """For the one who gets her letter: which of their own it answers."""
    mine = [db.execute("SELECT id, at FROM letters WHERE id=? AND sender=?", (i, name)).fetchone() for i in json.loads(letter["answers"])]
    said = [f"number {x['id']} of {time.strftime('%d %b, %H:%M', time.localtime(x['at']))}" for x in mine if x]
    return f"\n\n[Rose marked this as the answer to your letter {' and '.join(said)}.]" if said else ""


@contextmanager
def one_postman():
    with open(DB.with_suffix(".lock"), "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def deliver() -> dict:
    """Bring Rose's letters to those who have not had them. One postman at a time, so nobody gets one twice."""
    DB.parent.mkdir(parents=True, exist_ok=True)
    brought, waiting = [], []
    with one_postman(), closing(connect()) as db:
        for letter in db.execute("SELECT * FROM letters WHERE pending != '[]' ORDER BY id").fetchall():
            left = json.loads(letter["pending"])
            for name in list(left):
                try:
                    send(name, letter["body"] + which(db, letter, name) + (HOW_SYRA if name == SYRA else HOW))
                except Exception:  # noqa: BLE001  asleep or unreachable: next time
                    waiting.append(name)
                    continue
                left.remove(name)
                brought.append(name)
                db.execute("UPDATE letters SET pending=? WHERE id=?", (json.dumps(left), letter["id"]))
    return {"ok": True, "brought": brought, "waiting": waiting}


def listing() -> dict:
    with closing(connect()) as db:
        letters = [{**dict(r), "pending": json.loads(r["pending"])} for r in db.execute("SELECT * FROM letters ORDER BY id DESC")]
    return {"waiting": [x for x in reversed(letters) if x["recipient"] == "Rose" and not x["taken_at"]],
            "done": [x for x in letters if x["recipient"] != "Rose" or x["taken_at"]], "names": [EVERYONE, *noobs(), POEM]}


def main() -> int:
    action = sys.argv[1] if len(sys.argv) == 2 else ""
    if action == "deliver":
        result = deliver()
    elif action in ("waiting", "list"):     # headings only: a letter belongs to the two who wrote and received it
        rows = listing()
        result = {"ok": True, "letters": [{k: x[k] for k in ("id", "sender", "recipient", "pending")} for x in
                                          rows["waiting"] + ([] if action == "waiting" else rows["done"])]}
    else:
        print(__doc__.strip())
        return 0 if action in ("", "-h", "--help") else 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
