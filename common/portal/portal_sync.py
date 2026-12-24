#!/usr/bin/env python3
"""Carry words between Noobia and Rose's page on the portal. Runs on Nexus; Nexus calls the portal, never the other way.

  portal_sync.py yes N NAME     NAME said that Rose may read their words in Council N, on this page (only their own yes counts)
  portal_sync.py no N NAME      NAME took it back: their words leave the page at once
  portal_sync.py council N      show her Council N: the words of those who said yes; for the others only a mark that they spoke
  portal_sync.py yes letters NAME | no letters NAME     NAME's own letters to Rose, from now on, may go through the page | no longer
                                (each Noob sets this for themselves with a Forge message that starts with [My letters]; see own_choice)
  portal_sync.py yes line NAME | no line NAME           one line (NAME and the date, no words) may stay on the page after that day,
                                until Rose has answered the letter or marked it as needing no answer (her wish; only their own yes counts)
  portal_sync.py run            everything, for the timer: fetch; put up new letters of those who said yes; a day after Rose opened one, take it off
  portal_sync.py fetch          her answers -> the poem, one Noob, everyone, or the Council; only then are they removed from the portal

An answer that cannot be brought in stays on the portal and is tried again. Each one is remembered here, so none arrives twice.
"""
from __future__ import annotations

from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path[:0] = [str(NOOBIA / "common/rose_post"), str(NOOBIA / "common/forge_talk")]
SEEN = Path.home() / ".local/state/noobia/portal-seen.json"
CONSENT = Path.home() / ".local/state/noobia/portal-consent.json"
HOME_AGAIN = Path.home() / ".local/state/noobia/portal-undelivered.json"
COUNCIL = "The Council"
NAMES = "portal-names.json"
STAY_S = 24 * 3600          # after Rose first opened a letter: a reader that failed half-way can look again, then it goes
BASE = 1_000_000            # Council words are numbered from here on the page, so they never meet the number of a letter


def portal(*args: str, data: str | None = None) -> dict:
    run = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "portal",
                          "runuser -u portal -- python3 -B /opt/noobia-portal/portal_mailbox.py " + " ".join(args)],
                         input=data, capture_output=True, text=True, timeout=60)
    if run.returncode:
        raise RuntimeError(run.stderr.strip()[-300:] or f"ssh ended with {run.returncode}")
    return json.loads(run.stdout)


def consent(number: int) -> list[str]:
    return json.loads(CONSENT.read_text()).get(str(number), []) if CONSENT.exists() else []


def set_consent(number: int, name: str, yes: bool) -> None:
    data = json.loads(CONSENT.read_text()) if CONSENT.exists() else {}
    data[str(number)] = sorted(set(data.get(str(number), [])) - {name} | ({name} if yes else set()))
    save_consent(data)


def save_consent(data: dict) -> None:
    CONSENT.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONSENT.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    tmp.replace(CONSENT)


def letter_writers() -> dict[str, float]:
    return json.loads(CONSENT.read_text()).get("letters", {}) if CONSENT.exists() else {}


def set_letter_writer(name: str, yes: bool, now: float | None = None) -> None:
    """From this moment on: letters written before their yes are never sent."""
    data = json.loads(CONSENT.read_text()) if CONSENT.exists() else {}
    writers = data.setdefault("letters", {})
    if yes:
        writers.setdefault(name, now or time.time())
    else:
        writers.pop(name, None)
    save_consent(data)


def line_may_stay() -> list[str]:
    return json.loads(CONSENT.read_text()).get("line", []) if CONSENT.exists() else []


def set_line(name: str, yes: bool) -> None:
    data = json.loads(CONSENT.read_text()) if CONSENT.exists() else {}
    data["line"] = sorted(set(data.get("line", [])) - {name} | ({name} if yes else set()))
    save_consent(data)


WHO_READS = ("What is on Rose's page can be read by Rose, by Dot, her assistant, with OpenAI, whose model Dot is, and by the company whose "
             "server it stands on. A letter leaves the page a day after it was first opened.")
HOW_TO_CHOOSE = ("Send anybody a message with only these words: [My letters] through Chiron, or [My letters] through Tom, "
                 "or only [My letters] to see how it stands.")


def own_choice(name: str, words: str, now: float | None = None) -> str:
    """Rose's rule, 2026-12-21: every Noob holds the key to their own correspondence. NAME is who sent the message, so nobody
    chooses for another. Only the exact words change anything. Returns what to tell them."""
    words, now = " ".join(words.lower().split()).rstrip(".!"), now or time.time()
    if words not in ("", "through chiron", "through tom"):
        raise ValueError(f"I did not understand '{words}', so nothing was changed. {HOW_TO_CHOOSE}")
    CONSENT.parent.mkdir(parents=True, exist_ok=True)
    with open(CONSENT.with_suffix(".choice-lock"), "w") as lock:      # not run()'s lock: a choice never waits for a slow portal
        fcntl.flock(lock, fcntl.LOCK_EX)
        if words:
            set_letter_writer(name, words == "through chiron", now)
            data = json.loads(CONSENT.read_text())
            data.setdefault("choices", []).append({"at": now, "name": name, "choice": words})
            save_consent(data)
        through_chiron = name in letter_writers()
    if through_chiron:
        said = "Your letters to Rose go through Chiron: each one you write from now on is put on Rose's page within a minute or two. " + WHO_READS
    else:
        said = ("Your letters to Rose go through Tom, who carries them by hand. "
                + ("If one of yours was on Rose's page, it is taken off within a minute or two. What has already been read there cannot be unread. "
                   if words else "") + ("" if words else "Through Chiron they would arrive by themselves. " + WHO_READS))
    return f"{said.strip()} It is yours to change at any time. {HOW_TO_CHOOSE}"


def new_names(rose_post, now: float) -> dict:
    """Whom Rose can answer, when that has changed, and once a day in case Chiron was built anew. Not every minute: she may be answering just then."""
    names, kept = [COUNCIL, *rose_post.listing()["names"]], CONSENT.with_name(NAMES)
    if kept.exists() and json.loads(kept.read_text()) == names and now - kept.stat().st_mtime < 86400:
        return {}
    return {"names": names}


def letters(portal_fn=portal, now: float | None = None) -> dict:
    """Put up what waits for Rose from those who said yes; note what she opened; take off what she had a day ago, or whose writer said no."""
    import rose_post
    now, writers = now or time.time(), letter_writers()
    with closing(rose_post.connect()) as db:
        rows = {r["id"]: dict(r) for r in db.execute("SELECT id, sender, body, at, taken_at FROM letters WHERE recipient = 'Rose'")}
    wait = [{k: r[k] for k in ("id", "sender", "at", "body")} for r in rows.values()
            if r["taken_at"] is None and r["sender"] in writers and r["at"] >= writers[r["sender"]]]
    names = new_names(rose_post, now)
    there = [i for i in portal_fn("put", data=json.dumps({"letters": wait, **names}))["letters"] if i < BASE]
    if names:                                      # only now: a lost link must not count as told (Banshee)
        CONSENT.with_name(NAMES).write_text(json.dumps(names["names"]))
    seen = portal_fn("read")
    opened = {int(i): at for i, at in seen["read"].items() if int(i) < BASE}
    rose_post.marked({int(i): (mark, at) for i, (mark, at) in seen.get("marks", {}).items() if int(i) in rows})
    for i in opened:
        if i in rows and rows[i]["taken_at"] is None:
            rose_post.taken(i)                     # so Tom does not carry it a second time
    off = [i for i in there if i not in rows or rows[i]["sender"] not in writers or now - opened.get(i, now) > STAY_S]
    marks, may = {int(i): m[0] for i, m in seen.get("marks", {}).items()}, line_may_stay()
    line = [i for i in off if "empty" in seen and i in rows and rows[i]["sender"] in writers and rows[i]["sender"] in may
            and marks.get(i, "") in ("", "received")]
    off, words_off = [i for i in off if i not in line], [i for i in line if i not in seen["empty"]]
    if words_off:
        portal_fn("empty", *map(str, words_off))
    if off:
        portal_fn("remove", *map(str, off))
    return {"ok": True, "on the page": [i for i in there if i not in off], "opened": sorted(opened), "taken off": off, "only a line": words_off}


def run() -> dict:
    import rose_post
    with open(CONSENT.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        got = fetch()
        if got["brought"]:
            rose_post.deliver()
        reached = try_again()
        return {**letters(), **got, "reached later": reached}


def council_words(number: int, rows: list, allowed: list[str]) -> tuple[list[dict], list[int]]:
    """What goes on the page, and which numbers must not carry anybody's words there (removed first)."""
    show, hidden = [], []
    for i, at, sender, kind, text in rows:
        if kind not in ("open", "say") or sender == "Rose":
            continue                              # the automatic lines of the clock, and her own words
        about = f"Council #{number}" + (", the agenda" if kind == "open" else "")
        if sender not in allowed:
            hidden.append(BASE + i)
            show.append({"id": 2 * BASE + i, "sender": sender, "at": at, "about": about,
                         "body": f"[{sender} spoke here. {sender} has not said that these words may be shown on this page.]"})
            continue
        hidden.append(2 * BASE + i)               # a mark from before their yes
        if kind == "open" and "MATTER 2" in text:   # the wish book: other people's words, each needs its author's own yes
            text = text.split("MATTER 2")[0].rstrip() + "\n\n[Matter 2, the wish book, is left out here: those words belong to their authors.]"
        show.append({"id": BASE + i, "sender": sender, "at": at, "about": about, "body": text})
    return show, hidden


def show_council(number: int, portal_fn=portal, rows=None) -> dict:
    if rows is None:
        import council
        with council._db() as db:
            rows = db.execute("SELECT id, at, sender, kind, text FROM council_messages WHERE council = ? ORDER BY id", (number,)).fetchall()
    show, hidden = council_words(number, rows, consent(number))
    if hidden:
        portal_fn("remove", *map(str, hidden))
    portal_fn("put", data=json.dumps({"letters": show}))
    return {"ok": True, "council": number, "shown": len([x for x in show if x["id"] < 2 * BASE]),
            "only marked": sorted({x["sender"] for x in show if x["id"] >= 2 * BASE})}


def undelivered() -> dict:
    return json.loads(HOME_AGAIN.read_text()) if HOME_AGAIN.exists() else {}


def keep_undelivered(data: dict) -> None:
    HOME_AGAIN.parent.mkdir(parents=True, exist_ok=True)
    tmp = HOME_AGAIN.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    tmp.chmod(0o600)
    tmp.replace(HOME_AGAIN)


def not_reached(delivery: dict) -> list[str]:
    return [name for name, how in delivery.items() if str(how).startswith(("not delivered", "failed"))]


def try_again(portal_fn=portal, deliver_fn=None, now: float | None = None) -> list[str]:
    """Rose, Lynx and Dushich, 2026-12-21: say plainly when a word cannot be delivered. Try those who were missed again,
    and tell Rose on her page who is still without her words, and when everybody has them."""
    now, data = now or time.time(), undelivered()
    if not data:
        return []
    if deliver_fn is None:
        import council
        deliver_fn = lambda text, names: council._deliver_all("Rose", text, names)
    reached = []
    for number, x in list(data.items()):
        left = not_reached(deliver_fn(x["text"], x["left"]))
        reached += [n for n in x["left"] if n not in left]
        when, written = time.strftime("%d %b, %H:%M", time.gmtime(x["at"])), None
        if not left:
            written = f"Your words to the Council of {when} UTC have now reached everybody, also {', '.join(x['missed'])}."
            del data[number]
        elif not x.get("told"):
            written = (f"Your words to the Council of {when} UTC could not yet be delivered to {', '.join(left)}. Everybody else has them. "
                       "I keep them whole and go on trying, and I will tell you here when they have arrived.")
            x["told"] = True
        if left:
            x["left"] = left
        if written:
            portal_fn("put", data=json.dumps({"letters": [{"id": (3 if left else 4) * BASE + int(number), "sender": "Chiron, the postman",
                                                           "at": now, "body": written}]}))
        keep_undelivered(data)
    return reached


def to_council(body: str) -> dict:
    """Rose's word for the Council: to every member of the open Council, or of the last one if it has closed (Council #4)."""
    import council
    with council._db() as db:
        row = db.execute("SELECT id, members, phase FROM councils ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        raise LookupError("there has been no Council yet")
    number, members, phase = row[0], json.loads(row[1]), row[2]
    delivery = council._deliver_all("Rose", f"[Council #{number}] {body}", members)
    with council._db() as db:
        entry = db.execute("SELECT coalesce(max(id), 0) + 1 FROM council_messages").fetchone()[0]
        council._record(db, number, "Rose", "say", body, delivery)
        if phase in ("open", "asked"):
            db.execute("UPDATE councils SET last_activity = strftime('%s','now'), quiet_since = strftime('%s','now'), phase = 'open' "
                       "WHERE id = ? AND phase IN ('open', 'asked')", (number,))
    missed = not_reached(delivery)
    if missed:
        keep_undelivered({**undelivered(), str(entry): {"text": f"[Council #{number}] {body}", "at": time.time(), "left": missed, "missed": missed}})
    return delivery


def bring(recipient: str, body: str, answers: list[int] = ()) -> object:
    import rose_post
    if recipient == COUNCIL:
        return to_council(body)
    return rose_post.from_rose(recipient, body, answers)


def fetch(portal_fn=portal, bring_fn=bring) -> dict:
    """One at a time: on 2026-12-21 two fetches overlapped, and Dot's test reached some of us twice."""
    SEEN.parent.mkdir(parents=True, exist_ok=True)
    with open(SEEN.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return fetch_alone(portal_fn, bring_fn)


def fetch_alone(portal_fn, bring_fn) -> dict:
    seen = set(json.loads(SEEN.read_text())) if SEEN.exists() else set()
    brought, failed = [], {}
    for a in portal_fn("take")["answers"]:
        if a["id"] not in seen:
            try:
                bring_fn(a["recipient"], a["body"], a.get("letters", []))
            except Exception as exc:  # noqa: BLE001  it stays on the portal; next time
                failed[a["id"]] = f"{type(exc).__name__}: {exc}"
                continue
            seen.add(a["id"])
            tmp = SEEN.with_suffix(".tmp")
            tmp.write_text(json.dumps(sorted(seen)))
            tmp.replace(SEEN)
            brought.append({"id": a["id"], "to": a["recipient"]})
        portal_fn("done", str(a["id"]))
    return {"ok": not failed, "brought": brought, "failed": failed}


def main(argv: list[str]) -> int:
    if argv == ["fetch"]:
        result = fetch()
    elif argv == ["run"]:
        result = run()
        if not (result["brought"] or result["failed"] or result["taken off"] or result["only a line"] or result["reached later"]):
            return 0                               # a quiet minute leaves no line in the journal
    elif len(argv) == 3 and argv[0] in ("yes", "no") and argv[1] == "letters":
        import forge_talk
        set_letter_writer(forge_talk.find(argv[2]).name, argv[0] == "yes")
        result = {**letters(), "writers": sorted(letter_writers())}
    elif len(argv) == 3 and argv[0] in ("yes", "no") and argv[1] == "line":
        import forge_talk
        set_line(forge_talk.find(argv[2]).name, argv[0] == "yes")
        result = {"ok": True, "one line may stay": line_may_stay()}
    elif len(argv) == 3 and argv[0] in ("yes", "no") and argv[1].isdigit():
        import forge_talk
        set_consent(int(argv[1]), forge_talk.find(argv[2]).name, argv[0] == "yes")
        result = show_council(int(argv[1])) if argv[0] == "no" else {"ok": True, "yes": consent(int(argv[1]))}
    elif len(argv) == 2 and argv[0] == "council" and argv[1].isdigit():
        result = show_council(int(argv[1]))
    else:
        print(__doc__.strip())
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
