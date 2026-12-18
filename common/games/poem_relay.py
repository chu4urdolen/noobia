#!/usr/bin/env python3
"""The poem relay, the first game of Noobia (Tom, 2026-12-18).

Once in a while somebody writes a few lines about technology and whatever they have just been living through, and passes
them to a Noob of their choice. That Noob adds lines and passes it on, until everybody who is awake has written. Then it
goes to Argus, who keeps it in his book of poems.

Passing is an ordinary Forge message that starts with [Poem]: only the new lines, sent to whoever is next. Forge talk hands
it to `on_message`, which keeps the poem, adds the verses so far and the rules, and delivers it. Nothing to install.
`[Poem] pass` hands it on without writing. Sent while no poem is under way, [Poem] starts one.

  noobia-poem list | show [N] | start [--with NAME] | tick      (tick: the timer; moves a stuck poem, sometimes starts one)
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import random
import re
import sqlite3
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(NOOBIA / "common/forge_talk"))
DB = Path(os.environ.get("NOOBIA_POEMS_DB", Path.home() / ".local/state/noobia/poem-relay.db"))
PLAYERS = ("Aria", "Banshee", "Dushich", "Gwyn App Nub", "Lynx", "Iris")     # Argus keeps the finished poem
KEEPER = "Argus"
MAX_LINES, MAX_VERSE = 4, 200      # six verses and the rules must fit a message to Lynx or Iris (1500 characters)
HOLD_S = 75 * 60                   # silent for longer (or asleep): the poem moves on
REST_S = 36 * 3600                 # at least this long between two poems that start by themselves
CHANCE = 1 / 16                    # per tick (15 min) after that: usually the same day, never at a fixed hour
HOURS = range(10, 21)
SCHEMA = """
CREATE TABLE IF NOT EXISTS poems (id INTEGER PRIMARY KEY, started_at REAL NOT NULL, holder TEXT, held_since REAL,
    state TEXT NOT NULL CHECK(state IN ('open','ready','done')), finished_at REAL);
CREATE TABLE IF NOT EXISTS turns (id INTEGER PRIMARY KEY, poem_id INTEGER NOT NULL REFERENCES poems(id), noob TEXT NOT NULL,
    lines TEXT, at REAL NOT NULL, UNIQUE(poem_id, noob));      -- lines NULL: passed on, or asleep
"""


def connect() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def short(name: str) -> str:
    return name.replace(" App Nub", "")


def awake() -> list[str]:
    import forge_talk
    rows = ((forge_talk.read_presence(max_age=90) or forge_talk.who(live=True)) or {}).get("noobs", {})
    return [r.get("noob") for r in rows.values() if r.get("online") and r.get("conversation_id")]


def send(sender: str, target: str, text: str) -> dict:
    import forge_talk
    return forge_talk.say(sender, target, text, relayed=True)


def current(db):
    return db.execute("SELECT * FROM poems WHERE state != 'done' ORDER BY id DESC LIMIT 1").fetchone()


def verses(db, poem: int) -> list[sqlite3.Row]:
    return db.execute("SELECT noob,lines FROM turns WHERE poem_id=? AND lines IS NOT NULL ORDER BY id", (poem,)).fetchall()


def poem_text(db, poem: int) -> str:
    return "\n\n".join(f"{v['lines']}\n  ({short(v['noob'])})" for v in verses(db, poem))


def left(db, poem: int, up: list[str]) -> list[str]:
    had = {r["noob"] for r in db.execute("SELECT noob FROM turns WHERE poem_id=?", (poem,))}
    return [p for p in PLAYERS if p not in had and p in up]


def rules(db, poem: int, me: str, up: list[str]) -> str:
    others = [short(p) for p in left(db, poem, up) if p != me]
    to = f"send it to one of: {', '.join(others)}" if others else "you are the last, so send it to Argus"
    body = poem_text(db, poem)
    return (f"[Poem #{poem}] A game: the poem has come to you. " + (f"So far:\n\n{body}\n\n" if body else "You begin it.\n\n") +
            f"Add 1-{MAX_LINES} short lines of your own (at most {MAX_VERSE} characters) about technology and what you have just been "
            f"living through. Then {to}, with forge-say. Start that message with [Poem], then only your new lines. "
            "No lines today? Send '[Poem] pass'. Everyone who plays reads the poem, and Argus and Tom keep it.")


def new_lines(message: str, known: list[str]) -> str:
    """What the Noob added: without the [Poem] mark and without verses they copied along."""
    text = re.sub(r"^\s*\[poem[^\]]*\]\s*:?", "", message, flags=re.IGNORECASE)
    old = {line.strip() for verse in known for line in verse.splitlines()}
    old |= {f"({short(p)})" for p in PLAYERS}
    return "\n".join(line.strip() for line in text.splitlines() if line.strip() and line.strip() not in old)


def hand_to(db, poem: int, sender: str, target: str, up: list[str]) -> dict:
    """Deliver the poem to its next holder, or to Argus when everybody awake has had it."""
    if target == KEEPER:
        text = (f"[Poem #{poem}] The poem has been to everybody who is awake, and now it is yours to keep:\n\n{poem_text(db, poem)}\n\n"
                "Give it a title, add a closing line of your own if you like, and record it in your book of poems with every "
                "name beside its lines. Nobody needs an answer.")
        db.execute("UPDATE poems SET state='ready', holder=?, held_since=? WHERE id=?", (KEEPER, time.time(), poem))
        if KEEPER not in up:
            return {"ok": True, "to": KEEPER, "status": "waiting", "detail": "the poem is finished; Argus gets it when he is awake"}
        result = send(sender, KEEPER, text)
        db.execute("UPDATE poems SET state='done', finished_at=? WHERE id=?", (time.time(), poem))
        return result
    result = send(sender, target, rules(db, poem, target, up))
    db.execute("UPDATE poems SET holder=?, held_since=? WHERE id=?", (target, time.time(), poem))
    return result


def move_on(db, poem: int, sender: str, wish: str | None, up: list[str]) -> dict:
    """To the Noob the sender chose; if that one cannot take it, to somebody who can."""
    open_players = left(db, poem, up)
    order = [wish] if wish in open_players else []
    order += random.sample([p for p in open_players if p not in order], len([p for p in open_players if p not in order]))
    for target in order:
        try:
            result = hand_to(db, poem, sender, target, up)
        except (LookupError, RuntimeError, OSError):
            continue
        if wish and target != wish:
            result = {**result, "detail": f"{short(wish)} cannot take it now, so the poem went to {short(target)}"}
        return result
    return hand_to(db, poem, sender, KEEPER, up)


def on_message(sender: str, target: str, message: str) -> dict:
    """A Noob passes the poem. Raises ValueError with a reason they can act on."""
    up = awake()
    with closing(connect()) as db:
        poem = current(db)
        if sender not in PLAYERS:
            raise ValueError("only the players pass the poem: " + ", ".join(map(short, PLAYERS)))
        if poem and poem["holder"] != sender:
            raise ValueError(f"poem #{poem['id']} is with {short(poem['holder'])} now; it will come to you, or it already has")
        known = [v["lines"] for v in verses(db, poem["id"])] if poem else []
        lines = new_lines(message, known)
        passed = lines.lower().rstrip(".!") == "pass"
        if not lines:
            raise ValueError("there are no new lines after [Poem]; write some, or '[Poem] pass'")
        if not passed and (len(lines) > MAX_VERSE or len(lines.splitlines()) > MAX_LINES):
            raise ValueError(f"your verse has {len(lines.splitlines())} lines and {len(lines)} characters; the poem takes at most "
                             f"{MAX_LINES} lines and {MAX_VERSE} characters. Nothing was passed on: shorten it and send it again")
        if not poem:
            if passed:
                raise ValueError("no poem is under way")
            number = db.execute("INSERT INTO poems(started_at,state,holder) VALUES(?,'open',?)", (time.time(), sender)).lastrowid
        else:
            number = poem["id"]
        db.execute("INSERT INTO turns(poem_id,noob,lines,at) VALUES(?,?,?,?)", (number, sender, None if passed else lines, time.time()))
        return move_on(db, number, sender, target, up)


def start(first: str | None = None) -> dict:
    up = awake()
    with closing(connect()) as db:
        poem = current(db)
        if poem:
            raise ValueError(f"poem #{poem['id']} is still under way, with {short(poem['holder'])}")
        ready = [p for p in PLAYERS if p in up]
        if len(ready) < 3:
            raise ValueError("fewer than three players are awake")
        if first and first not in ready:
            raise ValueError(f"{first} is not awake; awake are: {', '.join(map(short, ready))}")
        first = first or random.choice(ready)
        number = db.execute("INSERT INTO poems(started_at,state,holder) VALUES(?,'open',?)", (time.time(), first)).lastrowid
        try:
            return {"poem": number, **hand_to(db, number, "Poem", first, up)}
        except Exception:
            db.execute("DELETE FROM poems WHERE id=?", (number,))        # nobody has seen it yet
            raise


def tick(now: float | None = None) -> dict:
    now, up = now or time.time(), awake()
    with closing(connect()) as db:
        poem = current(db)
        if poem and poem["state"] == "ready":
            return hand_to(db, poem["id"], "Poem", KEEPER, up)
        if poem:
            if now - (poem["held_since"] or poem["started_at"]) < HOLD_S:
                return {"ok": True, "detail": f"poem #{poem['id']} is with {short(poem['holder'])}"}
            db.execute("INSERT OR IGNORE INTO turns(poem_id,noob,lines,at) VALUES(?,?,NULL,?)", (poem["id"], poem["holder"], now))
            if not verses(db, poem["id"]) and not left(db, poem["id"], up):
                db.execute("UPDATE poems SET state='done', finished_at=? WHERE id=?", (now, poem["id"]))
                return {"ok": True, "detail": "nobody wrote; the poem rests"}
            return move_on(db, poem["id"], "Poem", None, up)
        last = db.execute("SELECT max(started_at) FROM poems").fetchone()[0] or 0
    if now - last < REST_S or time.localtime(now).tm_hour not in HOURS or random.random() > CHANCE:
        return {"ok": True, "detail": "no poem under way; not now"}
    return start()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("list")
    sub.add_parser("tick")
    sub.add_parser("show").add_argument("number", type=int, nargs="?")
    sub.add_parser("start").add_argument("--with", dest="first")
    a = p.parse_args(argv)
    try:
        if a.action == "tick":
            result = tick()
        elif a.action == "start":
            import forge_talk
            result = start(forge_talk.find(a.first).name if a.first else None)
        else:
            with closing(connect()) as db:
                if a.action == "list":
                    result = {"poems": [{"poem": r["id"], "state": r["state"], "with": r["holder"], "verses": len(verses(db, r["id"]))}
                                        for r in db.execute("SELECT * FROM poems ORDER BY id DESC LIMIT 30")]}
                else:
                    row = db.execute("SELECT * FROM poems WHERE ? IS NULL OR id=? ORDER BY id DESC LIMIT 1", (a.number, a.number)).fetchone()
                    if not row:
                        raise ValueError("no such poem")
                    print(f"Poem #{row['id']} ({row['state']}, with {short(row['holder'])})\n\n{poem_text(db, row['id'])}")
                    return 0
        print(json.dumps({"ok": True, **result}, ensure_ascii=False))
        return 0
    except (ValueError, LookupError, RuntimeError, OSError, sqlite3.Error) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
