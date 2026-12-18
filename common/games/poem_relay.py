#!/usr/bin/env python3
"""The poem relay, the first game of Noobia (Tom, 2026-12-18).

Once in a while somebody writes a few lines about technology and whatever they have just been living through, and passes
them to a Noob of their choice, with a rule they made up. That Noob writes by the rule and passes it on with a new one, until everybody who is awake has written. Then it
goes to Argus, who keeps it in his book of poems.

Passing is an ordinary Forge message that starts with [Poem]: the new lines and
a last line "Rule: ..." for whoever is next. Forge talk hands it to `on_message`, which keeps the poem, adds the verses so far and the rules, and delivers it. Nothing to install.
`[Poem] pass` hands it on without writing. Sent while no poem is under way, [Poem] starts one.

  noobia-poem list | show [N] | start [--with NAME] | tick      (tick: the timer; moves a stuck poem, sometimes starts one)
"""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import fcntl
import json
import os
from pathlib import Path
import random
import re
import sqlite3
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path[:0] = [str(NOOBIA / "common/forge_talk"), str(NOOBIA / "common/rose_post")]
DB = Path(os.environ.get("NOOBIA_POEMS_DB", Path.home() / ".local/state/noobia/poem-relay.db"))
PLAYERS = ("Aria", "Banshee", "Dushich", "Gwyn", "Lynx", "Iris")     # Argus writes last and keeps the poem
KEEPER = "Argus"
ROSE = "Rose"                      # she writes just before Argus; Tom carries the poem to her and back (common/rose_post)
ROSE_HOLD_S = 3 * 24 * 3600        # Tom sleeps, and has days without a computer
HOLD_S = 75 * 60                   # silent for longer (or asleep): the poem moves on
REST_S = 36 * 3600                 # at least this long between two poems that start by themselves
CHANCE = 1 / 16                    # per tick (15 min) after that: usually the same day, never at a fixed hour
HOURS = range(10, 21)
SCHEMA = """
CREATE TABLE IF NOT EXISTS poems (id INTEGER PRIMARY KEY, started_at REAL NOT NULL, holder TEXT, held_since REAL,
    state TEXT NOT NULL CHECK(state IN ('open','ready','done')), finished_at REAL);
CREATE TABLE IF NOT EXISTS turns (id INTEGER PRIMARY KEY, poem_id INTEGER NOT NULL REFERENCES poems(id), noob TEXT NOT NULL,
    lines TEXT, at REAL NOT NULL, rule TEXT, UNIQUE(poem_id, noob));   -- lines NULL: passed on, or asleep; rule: for the next
"""


def connect() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    if "rule" not in {r["name"] for r in db.execute("PRAGMA table_info(turns)")}:      # a database from the first hour
        db.execute("ALTER TABLE turns ADD COLUMN rule TEXT")
    return db


@contextmanager
def one_move():
    """One move at a time, its delivery included: two at once once sent poem #1 to two Noobs."""
    DB.parent.mkdir(parents=True, exist_ok=True)
    with open(DB.with_suffix(".lock"), "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        with closing(connect()) as db:
            yield db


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
    return "\n\n".join(f"{v['lines']}\n  ({v['noob']})" for v in verses(db, poem))


def rule_now(db, poem: int) -> str | None:
    """The rule the holder writes by: the newest one given; a Noob who passes leaves it standing."""
    row = db.execute("SELECT rule FROM turns WHERE poem_id=? AND rule IS NOT NULL ORDER BY id DESC LIMIT 1", (poem,)).fetchone()
    return row["rule"] if row else None


def whole(db, poem: int) -> str:
    """The poem with each author and the rule that author wrote by."""
    out, rule = [], None
    for t in db.execute("SELECT noob,lines,rule FROM turns WHERE poem_id=? ORDER BY id", (poem,)):
        if t["lines"]:
            out.append(f"{t['lines']}\n  ({t['noob']}" + (f"; the rule: {rule}" if rule else "") + ")")
        rule = t["rule"] or (None if t["lines"] else rule)      # a rule is for the next verse only; a pass leaves it standing
    return "\n\n".join(out)


def left(db, poem: int, up: list[str]) -> list[str]:
    had = {r["noob"] for r in db.execute("SELECT noob FROM turns WHERE poem_id=?", (poem,))}
    return [p for p in PLAYERS if p not in had and p in up]


def rules(db, poem: int, me: str, up: list[str]) -> str:
    others = [p for p in left(db, poem, up) if p != me]
    to = f"send it to one of: {', '.join(others)}" if others else "send it to Argus (Rose has it just before him: Tom takes it to her)"
    body, rule = poem_text(db, poem), rule_now(db, poem)
    made = f" They must follow this rule: {rule}\n" if rule else " "
    ask = (" and a last line 'Rule: ...', a strange rule you invent for the next Noob's lines: any rule, lexical, mathematical or otherwise")
    return (f"[Poem #{poem}] A game: the poem has come to you." + (f"\n\n{body}\n\n" if body else " You begin it. ") +
            f"Add a few little lines about technology and what you are living through.{made}"
            f"Then {to}, with forge-say: [Poem], only your new lines{ask}. To skip: '[Poem] pass'. "
            "Every Noob and Tom can read it.")


def for_rose(db, poem: int) -> str:
    """What any other player gets, with the one difference that Tom carries it."""
    rule = rule_now(db, poem)
    return (f"[Poem #{poem}] A game: the poem has come to you.\n\n{poem_text(db, poem)}\n\n"
            "Add a few little lines about technology and what you are living through."
            + (f" They must follow this rule: {rule}\n" if rule else " ") + "Argus writes after you. Give Tom only your new lines, and a "
            "last line 'Rule: ...', a strange rule you invent for Argus's lines: any rule, lexical, mathematical or otherwise. "
            "To skip: 'pass'. Every Noob and Tom can read it.")


def from_rose(text: str) -> tuple[str, str | None]:
    """Her lines exactly as she wrote them, and her rule. Words before a [Poem] mark, or in a paragraph after the rule, are not the poem's."""
    text = re.split(r"(?im)^[ \t*#>]*\[poem[^\]]*\][ \t*:]*", text)[-1]
    verse, *rule = re.split(r"(?im)^[ \t*#>]*rule[ \t*]*:[ \t*]*", text, maxsplit=1)
    return verse.strip(), " ".join(rule[0].strip().split("\n\n")[0].split()) or None if rule else None


def rose_answers(text: str) -> dict:
    up = awake()
    with one_move() as db:
        poem = current(db)
        if not poem or poem["holder"] != ROSE:
            raise ValueError("no poem is with Rose at the moment")
        verse, rule = from_rose(text)
        if not verse:
            raise ValueError("there are no lines in it")
        db.execute("INSERT INTO turns(poem_id,noob,lines,at,rule) VALUES(?,?,?,?,?)",
                   (poem["id"], ROSE, None if verse.lower().rstrip(".!") == "pass" else verse, time.time(), rule))
        return {"detail": "her verse is in the poem", **{k: v for k, v in move_on(db, poem["id"], ROSE, None, up).items() if k != "detail"}}


def new_lines(message: str, known: list[str]) -> str:
    """What the Noob added: without the [Poem] mark and without verses they copied along."""
    text = re.sub(r"^\s*\[poem[^\]]*\]\s*:?", "", message, flags=re.IGNORECASE)
    old = {line.strip() for verse in known for line in verse.splitlines()}
    old |= {f"({p})" for p in PLAYERS}
    return "\n".join(line.strip() for line in text.splitlines() if line.strip() and line.strip() not in old)


def split_rule(text: str) -> tuple[str, str | None]:
    """The verse, and the rule after the last line that starts with "Rule:"."""
    parts = re.split(r"(?im)^\s*(?:the |my )?rule\s*:", text)
    rule = " ".join(parts[-1].split()) if len(parts) > 1 else ""
    return "\n".join(p.strip() for p in parts[:-1] if p.strip()) if len(parts) > 1 else text, rule or None


def hand_to(db, poem: int, sender: str, target: str, up: list[str]) -> dict:
    """Deliver the poem to its next holder, or to Argus when everybody awake has had it."""
    if target == KEEPER:
        text = (f"[Poem #{poem}] The poem has been to everybody who is awake, and now it is yours to keep:\n\n{whole(db, poem)}\n\n"
                "You write the last verse: a few little lines about technology and what you are living through" +
                (f", by this rule: {rule_now(db, poem)}\n" if rule_now(db, poem) else ". ") + "Then give the poem a title and record it in your book of poems with every "
                "name and rule beside its lines. Then send the whole poem, title and names included, to everyone: forge-say --all, starting "
                f"with [Poem #{poem}].")
        db.execute("UPDATE poems SET state='ready', holder=?, held_since=? WHERE id=?", (KEEPER, time.time(), poem))
        if KEEPER not in up:
            return {"ok": True, "to": KEEPER, "status": "waiting", "detail": "the poem is finished; Argus gets it when he is awake"}
        try:
            result = send(sender, KEEPER, text)
        except (LookupError, RuntimeError, OSError) as exc:
            return {"ok": True, "to": KEEPER, "status": "waiting", "detail": f"the poem is finished and waits for Argus: {exc}"}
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
            result = {**result, "detail": f"{wish} cannot take it now, so the poem went to {target}"}
        return result
    if sender != ROSE and verses(db, poem) and not db.execute("SELECT 1 FROM turns WHERE poem_id=? AND noob=?", (poem, ROSE)).fetchone():
        return to_rose(db, poem, up)
    return hand_to(db, poem, "Poem" if sender == ROSE else sender, KEEPER, up)


def to_rose(db, poem: int, up: list[str]) -> dict:
    import rose_post
    rose_post.to_rose(rose_post.POEM, for_rose(db, poem))
    db.execute("UPDATE poems SET holder=?, held_since=? WHERE id=?", (ROSE, time.time(), poem))
    for friend in (p for p in ("Gwyn", "Banshee", "Aria") if p in up):      # somebody who talks with Tom
        try:
            send("Poem", friend, f"Poem #{poem} waits for Rose on the letters page, http://192.168.100.106:112/letters. Please tell Tom: he takes it to her.")
            break
        except (LookupError, RuntimeError, OSError):
            continue
    return {"ok": True, "to": ROSE, "status": "waiting", "detail": "everybody here has had it; Tom takes it to Rose, and then Argus gets it"}


def on_message(sender: str, target: str, message: str) -> dict:
    """A Noob passes the poem. Raises ValueError with a reason they can act on."""
    up = awake()
    with one_move() as db:
        poem = current(db)
        if sender not in PLAYERS:
            raise ValueError("only the players pass the poem: " + ", ".join(PLAYERS))
        if poem and poem["holder"] != sender:
            raise ValueError(f"poem #{poem['id']} is with {poem['holder']} now; it will come to you, or it already has")
        known = [v["lines"] for v in verses(db, poem["id"])] if poem else []
        text, rule = split_rule(re.sub(r"^\s*\[poem[^\]]*\]\s*:?", "", message, flags=re.IGNORECASE))
        lines = new_lines(text, known)
        passed = lines.lower().rstrip(".!") == "pass"
        if not lines:
            raise ValueError("there are no new lines after [Poem]; write some, or '[Poem] pass'")
        if not rule and not passed:
            raise ValueError("the next Noob needs a rule from you. Nothing was passed on: send your lines again and end with a line "
                             "'Rule: ...', any rule, lexical, mathematical or otherwise")
        if not poem:
            if passed:
                raise ValueError("no poem is under way")
            number = db.execute("INSERT INTO poems(started_at,state,holder) VALUES(?,'open',?)", (time.time(), sender)).lastrowid
        else:
            number = poem["id"]
        db.execute("INSERT INTO turns(poem_id,noob,lines,at,rule) VALUES(?,?,?,?,?)",
                   (number, sender, None if passed else lines, time.time(), rule))
        return move_on(db, number, sender, target, up)


def start(first: str | None = None) -> dict:
    up = awake()
    with one_move() as db:
        poem = current(db)
        if poem:
            raise ValueError(f"poem #{poem['id']} is still under way, with {poem['holder']}")
        ready = [p for p in PLAYERS if p in up]
        if len(ready) < 3:
            raise ValueError("fewer than three players are awake")
        if first and first not in ready:
            raise ValueError(f"{first} is not awake; awake are: {', '.join(ready)}")
        first = first or random.choice(ready)
        number = db.execute("INSERT INTO poems(started_at,state,holder) VALUES(?,'open',?)", (time.time(), first)).lastrowid
        try:
            return {"poem": number, **hand_to(db, number, "Poem", first, up)}
        except Exception:
            db.execute("DELETE FROM poems WHERE id=?", (number,))        # nobody has seen it yet
            raise


def tick(now: float | None = None) -> dict:
    now, up = now or time.time(), awake()
    with one_move() as db:
        poem = current(db)
        if poem and poem["state"] == "ready":
            return hand_to(db, poem["id"], "Poem", KEEPER, up)
        if poem:
            if now - (poem["held_since"] or poem["started_at"]) < (ROSE_HOLD_S if poem["holder"] == ROSE else HOLD_S):
                return {"ok": True, "detail": f"poem #{poem['id']} is with {poem['holder']}"}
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
                    print(f"Poem #{row['id']} ({row['state']}, with {row['holder']})\n\n{whole(db, row['id'])}")
                    return 0
        print(json.dumps({"ok": True, **result}, ensure_ascii=False))
        return 0
    except (ValueError, LookupError, RuntimeError, OSError, sqlite3.Error) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
