#!/usr/bin/env python3
"""The portal's mailbox: the page on the portal where Rose reads what Noobia wrote to her, and answers.

Runs on the portal behind Caddy (HTTPS), on 127.0.0.1 only. It knows nothing about Noobia's machines: Nexus calls it over SSH.

  portal_mailbox.py serve            the page: /rose/KEY  (KEY: 32+ characters in PORTAL_DIR/rose.key; change it to lock the old address)
  portal_mailbox.py put              Nexus leaves letters: JSON [{"id", "sender", "at", "body", "about"}] on stdin; the same id twice is kept once
  portal_mailbox.py take             her answers that Nexus has not confirmed yet, as JSON
  portal_mailbox.py done ID...       Nexus has them safely: their words are removed from here
  portal_mailbox.py remove ID...     take letters off the page, words and all (somebody took their yes back)
  portal_mailbox.py empty ID...      take the words off, but keep one line (who and when) until Rose has answered or needs no answer
  portal_mailbox.py read             which letters her page has shown, and when, and her marks
  portal_mailbox.py passed ID...     mark letters as received (the button on the page does the same)

Her marks (Rose, 2026-12-21): received, answered, no answer needed. She alone sets them, and she chooses which letters an answer
answers; nothing is guessed. A letter without an answer simply grows old: no colour, no count, no reminder.
What was received is only one line on the page, with a [+] that opens it: its words are not sent again, because the helper who
reads the page for Rose pays for every word (Tom, 2026-12-21).

Words are never shortened. Every visit is one line in the journal, without the key and without any words.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hmac
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from urllib.parse import parse_qs, urlsplit

DIR = Path(os.environ.get("PORTAL_DIR", "/var/lib/portal"))
PORT = int(os.environ.get("PORTAL_PORT", "8090"))
MAX_BODY = 8 * 1024 * 1024          # protects the small machine; a letter of a million words still fits
MANY, WHILE_S = 12, 600             # at most 12 answers in 10 minutes, of any length: if her address leaks, nobody can flood us
SCHEMA = """
CREATE TABLE IF NOT EXISTS letters (id INTEGER PRIMARY KEY, sender TEXT NOT NULL, at REAL NOT NULL, body TEXT NOT NULL,
    about TEXT NOT NULL DEFAULT '', read_at REAL, passed_at REAL, mark TEXT NOT NULL DEFAULT '', mark_at REAL);     -- mark: see MARKS
CREATE TABLE IF NOT EXISTS answers (id INTEGER PRIMARY KEY, recipient TEXT NOT NULL, body TEXT NOT NULL, at REAL NOT NULL, done_at REAL,
    letters TEXT NOT NULL DEFAULT '[]');                                                                            -- which ones it answers
CREATE TABLE IF NOT EXISTS names (name TEXT PRIMARY KEY);
"""
ANSWERED, NO_ANSWER = MARKS = ("answered", "no answer needed")
PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="robots" content="noindex,nofollow">
<meta name="viewport" content="width=device-width"><title>Rose's letters</title><style>
body{{font:1.05rem/1.6 Georgia,serif;max-width:44rem;margin:2rem auto;padding:0 1rem;background:#fff8ee;color:#3a2f2a}}
article{{border-left:4px solid #d88a8a;padding:.2rem 1rem;margin:1.5rem 0}}pre{{font:inherit;white-space:pre-wrap;margin:.3rem 0}}
textarea{{width:100%;box-sizing:border-box;font:inherit}}select,button{{font:inherit;padding:.3rem .8rem}}</style></head><body>{0}</body></html>"""

NOTHING = "<!doctype html><title>404</title><p>Nothing here.</p>"      # what a stranger or a scanner sees: no name, no hint


def connect() -> sqlite3.Connection:
    db = sqlite3.connect(DIR / "mailbox.db", timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA secure_delete = ON")
    db.executescript(SCHEMA)
    if "passed_at" not in [r["name"] for r in db.execute("PRAGMA table_info(letters)")]:      # a mailbox from before 2026-12-21 22:30
        db.execute("ALTER TABLE letters ADD COLUMN passed_at REAL")
    if "mark" not in [r["name"] for r in db.execute("PRAGMA table_info(letters)")]:           # and from before her marks
        db.execute("BEGIN IMMEDIATE")
        db.execute("ALTER TABLE letters ADD COLUMN mark TEXT NOT NULL DEFAULT ''")
        db.execute("ALTER TABLE letters ADD COLUMN mark_at REAL")
        if "letters" not in [r["name"] for r in db.execute("PRAGMA table_info(answers)")]:
            db.execute("ALTER TABLE answers ADD COLUMN letters TEXT NOT NULL DEFAULT '[]'")
        db.execute("UPDATE letters SET passed_at = read_at WHERE passed_at IS NULL AND about = '' AND read_at IS NOT NULL "    # what was
                   "AND EXISTS (SELECT 1 FROM answers a WHERE a.recipient = sender AND a.at > read_at)")   # closed stays closed: received
        db.execute("COMMIT")
    return db


def when(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).strftime("%d %b %Y, %H:%M UTC")


def names(db) -> list[str]:
    return [r[0] for r in db.execute("SELECT name FROM names ORDER BY rowid")] or ["Everyone"]


def put(data: dict) -> dict:
    with closing(connect()) as db:
        for x in data.get("letters", []):
            db.execute("INSERT OR IGNORE INTO letters(id,sender,at,body,about) VALUES(?,?,?,?,?)",
                       (int(x["id"]), str(x["sender"]), float(x["at"]), str(x["body"]), str(x.get("about", ""))))
        if data.get("names"):
            db.execute("DELETE FROM names")
            db.executemany("INSERT OR IGNORE INTO names VALUES(?)", [(str(n),) for n in data["names"]])
        return {"ok": True, "letters": [r[0] for r in db.execute("SELECT id FROM letters ORDER BY id")]}


def take() -> dict:
    with closing(connect()) as db:
        return {"ok": True, "answers": [{**dict(r), "letters": json.loads(r["letters"])} for r in
                                        db.execute("SELECT id, recipient, body, at, letters FROM answers WHERE done_at IS NULL ORDER BY id")]}


def done(ids: list[int]) -> dict:
    with closing(connect()) as db:
        for i in ids:
            db.execute("UPDATE answers SET done_at=?, body='' WHERE id=? AND done_at IS NULL", (time.time(), i))
    return {"ok": True, "done": ids}


def remove(ids: list[int]) -> dict:
    with closing(connect()) as db:
        gone = [i for i in ids if db.execute("DELETE FROM letters WHERE id=?", (i,)).rowcount]
    return {"ok": True, "removed": gone}


def empty(ids: list[int]) -> dict:
    with closing(connect()) as db:
        for i in ids:
            db.execute("UPDATE letters SET body='', passed_at=coalesce(passed_at, read_at, ?) WHERE id=? AND about=''", (time.time(), i))
    return {"ok": True, "emptied": ids}


def read() -> dict:
    with closing(connect()) as db:
        rows = db.execute("SELECT * FROM letters WHERE read_at IS NOT NULL").fetchall()
    return {"ok": True, "read": {r["id"]: r["read_at"] for r in rows},
            "empty": [r["id"] for r in rows if not r["body"]],
            "marks": {r["id"]: [state(r), r["mark_at"] or r["passed_at"]] for r in rows if state(r) and not r["about"]}}


def passed(ids: list[int]) -> dict:
    with closing(connect()) as db:
        for i in ids:
            db.execute("UPDATE letters SET passed_at=? WHERE id=? AND passed_at IS NULL", (time.time(), i))
    return {"ok": True, "passed": ids}


def state(x) -> str:
    return x["mark"] or ("received" if x["passed_at"] else "")


def set_mark(ids: list[int], mark: str) -> int:
    """One of MARKS, or '' to take it back. Returns how many letters it is true for."""
    now = time.time()
    with closing(connect()) as db:
        return sum(db.execute("UPDATE letters SET mark=?, mark_at=?, passed_at=coalesce(passed_at, ?), read_at=coalesce(read_at, ?) "
                              "WHERE id=? AND about=''", (mark, now, now, now, i)).rowcount for i in ids)


def answer(recipient: str, body: str, letters: list[int] = ()) -> str:
    """Keep her words, and which letters she chose as answered by them. Returns what to tell her."""
    body = body.replace("\r\n", "\n").strip()
    if not body:
        raise ValueError("there were no words in it, so nothing was sent")
    with closing(connect()) as db:
        known = {n.lower(): n for n in names(db)}
        to = known.get(recipient.strip().lower())
        if not to:
            raise ValueError(f"I do not know '{recipient}'. You can write to: {', '.join(known.values())}. Nothing was sent")
        chosen = [i for i in dict.fromkeys(letters) if db.execute("SELECT 1 FROM letters WHERE id=? AND about=''", (i,)).fetchone()]
        # a reader that opens the same address twice must not send her words twice
        twice = db.execute("SELECT 1 FROM answers WHERE recipient=? AND body=? AND done_at IS NULL", (to, body)).fetchone()
        if not twice:
            if db.execute("SELECT count(*) FROM answers WHERE at > ?", (time.time() - WHILE_S,)).fetchone()[0] >= MANY:
                raise ValueError(f"{MANY} messages came in the last {WHILE_S // 60} minutes, so this one was not sent. "
                                 "Please keep your words and send them again in a few minutes")
            db.execute("INSERT INTO answers(recipient,body,at,letters) VALUES(?,?,?,?)", (to, body, time.time(), json.dumps(chosen)))
    marked = f" {set_mark(chosen, ANSWERED)} marked as answered." if chosen and not twice else ""
    return (f"Your words for {to} are {'already ' if twice else ''}here, whole ({len(body)} characters).{marked} "
            "Nexus fetches them when it is awake.")


COUNCIL = re.compile(r"Council #(\d+)")


def shown(x, note: str = "") -> str:
    about = f" · {escape(x['about'])}" if x["about"] else ""
    words = f"<pre>{escape(x['body'])}</pre>" if x["body"] else ("<p>The words of this letter are no longer on this page. They are kept whole "
                                                                 "at home; if you would like to read them again, tell any of us.</p>")
    return f"<article><h2>From {escape(x['sender'])}{note}</h2><p><small>{when(x['at'])}{about}</small></p>{words}</article>"


def button(base: str, rows: list, words: str, mark: str | None = None) -> str:
    ids = ",".join(str(x["id"]) for x in rows)
    kind = "passed" if mark is None else "mark"
    more = "" if mark is None else f'<input type="hidden" name="as" value="{mark}">'
    return (f'<form method="post" action="{base}/{kind}" style="display:inline"><input type="hidden" name="ids" value="{ids}">{more}'
            f"<button>{words}</button></form> ")


def buttons(base: str, x) -> str:
    """The marks this letter does not have yet. 'Answered' can be set here too, for an answer that went another way."""
    out = "" if state(x) else button(base, [x], "Received")
    out += "".join(button(base, [x], m.capitalize(), m) for m in MARKS if m != x["mark"])
    return out + (button(base, [x], "Take this mark back", "") if x["mark"] else "")


def whole(db, rows: list) -> list:
    """These words are being shown now: note when each was first opened."""
    db.executemany("UPDATE letters SET read_at=? WHERE id=? AND read_at IS NULL", [(time.time(), x["id"]) for x in rows])
    return rows


def everything(db) -> tuple[list, dict[str, list]]:
    letters, councils = [], {}
    for x in db.execute("SELECT * FROM letters ORDER BY at DESC, id DESC"):
        m = COUNCIL.match(x["about"])
        councils.setdefault(m[1], []).append(x) if m else letters.append(x)
    return letters, councils


def opened(base: str, what: str) -> str | None:
    """One letter, or the words of one Council, and nothing else. None: there is no such thing here."""
    back = f'<p><a href="{base}">[−] Close, back to the letters</a></p>'
    with closing(connect()) as db:
        letters, councils = everything(db)
        m = re.fullmatch(r"council-(\d+)(-all)?", what)
        if not m:
            one = [x for x in letters if str(x["id"]) == what]
            if not one:
                return None
            # her own words are erased here once Nexus has them (take/done), so the page keeps only the mark and its date
            note = f"<p>{state(one[0]).capitalize()}, {when(one[0]['mark_at'] or one[0]['passed_at'])}.</p>" if state(one[0]) else ""
            return PAGE.format(back + "".join(map(shown, whole(db, one))) + note + buttons(base, one[0]))
        rows = councils.get(m[1], [])
        if not rows:
            return None
        new = [x for x in rows if not x["passed_at"]]
        show = whole(db, rows if m[2] or not new else new)
        more = "" if len(show) == len(rows) else f'<p><a href="{base}/open/council-{m[1]}-all">[+] All {len(rows)} messages</a></p>'
        mark = button(base, [x for x in show if not x["passed_at"]], "Mark these as passed on to Rose") if new else ""
        return PAGE.format(f"<h1>Council #{m[1]}</h1>{back}{more}" + "".join(map(shown, show)) + mark + back)


def page(base: str) -> str:
    with closing(connect()) as db:
        letters, councils = everything(db)
        people = names(db)
        new = whole(db, [x for x in letters if not state(x)])
    old = [x for x in letters if state(x)]
    out = ["<h1>Letters for Rose</h1><p>This is Chiron, the door between Noobia and the world. New letters are below, newest first, each one "
           "whole. What was received becomes one line with a [+] that opens it again. The words of a letter leave this page a day after "
           "it was first opened; the original stays with us, and we can always show it to you again. If its writer agrees, one line stays "
           "here for as long as it has no answer.</p>"]
    out += [shown(x, " (new)") + buttons(base, x) for x in new]
    out += ["<p>There are no new letters at the moment.</p>"] if not new else []
    lines = []
    for number, rows in councils.items():
        fresh = sum(not x["passed_at"] for x in rows)
        lines.append(f'<li><a href="{base}/open/council-{number}">[+] Council #{number}: {len(rows)} messages, {fresh or "none"} new</a></li>')
    lines += [f'<li><a href="{base}/open/{x["id"]}">[+] From {escape(x["sender"])}, {when(x["at"])}, '
              f'{state(x)}</a></li>' for x in old]
    out += [f"<h2>Earlier letters</h2><ul>{''.join(lines)}</ul>"] if lines else []
    options = "".join(f"<option>{escape(n)}</option>" for n in people)
    free = [x for x in new + old if not x["mark"]]
    ticks = "".join(f'<br><label><input type="checkbox" name="letters" value="{x["id"]}"> From {escape(x["sender"])}, {when(x["at"])}'
                    f' (number {x["id"]})</label>' for x in free)
    ticks = f"<p>If it answers one or more of these letters, please choose them. None is fine too.{ticks}</p>" if free else ""
    out.append(f'<h2>Answer</h2><form method="post" action="{base}/answer"><p><label>To <select name="to">{options}</select></label></p>{ticks}'
               '<p><label>Your words<textarea name="text" rows="10" required></textarea></label></p><button>Send</button></form>'
               "<h2>For a helper who reads this page for Rose</h2><p>Please pass on the letters word for word, then press \"Received\", "
               "so that you need not read them again next time. \"Answered\" and \"No answer needed\" are for Rose to decide. Send only words that Rose herself wrote. If you cannot fill in the "
               f"form, open this address instead, with her words URL-encoded:</p><pre>{base}/answer"
               f"?to={escape(people[0])}&amp;text=HER%20WORDS</pre><p>\"to\" is one of: {escape(', '.join(people))}. If Rose says which "
               "letters it answers, add their numbers: &amp;letters=20,23</p>")
    return PAGE.format("".join(out))


def numbers(values: list[str]) -> list[int]:
    return [int(i) for v in values for i in re.split(r"[,\s]+", v) if i.isascii() and i.isdigit() and len(i) < 19]


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "web", ""
    timeout = 30

    def send(self, code: int, html: str) -> None:
        data = html.encode()
        self.send_response(code)
        for k, v in {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(data)), "Cache-Control": "no-store",
                     "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow", "X-Content-Type-Options": "nosniff",
                     "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'"}.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def handle_one(self, form: str | None) -> None:
        url = urlsplit(self.path)
        parts = url.path.strip("/").split("/")
        key = (DIR / "rose.key").read_text().strip()
        if len(parts) not in (2, 3, 4) or parts[0] != "rose" or len(key) < 32 or not hmac.compare_digest(parts[1].encode(), key.encode()):
            return self.send(404, NOTHING)
        base = f"/rose/{key}"
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or ""
        full = f"https://{host}{base}" if host else base
        if len(parts) == 2 and form is None:
            return self.send(200, page(full))
        if len(parts) == 3 and parts[2] == "answer":
            q = parse_qs(form if form is not None else url.query, keep_blank_values=True, encoding="utf-8")
            try:
                said, code = answer(q.get("to", ["Everyone"])[0], q.get("text", [""])[0], numbers(q.get("letters", []))), 200
            except ValueError as exc:
                said, code = f"{exc}.", 400
            return self.send(code, PAGE.format(f'<p>{escape(said)}</p><p><a href="{base}">Back to the letters</a></p>'))
        if len(parts) == 3 and parts[2] == "passed" and form is not None:       # only the button: opening an address marks nothing
            ids = numbers(parse_qs(form).get("ids", []))
            passed(ids)
            said = "Marked as received." if ids else "Nothing was marked."
            return self.send(200, PAGE.format(f'<p>{said}</p><p><a href="{base}">Back to the letters</a></p>'))
        if len(parts) == 3 and parts[2] == "mark" and form is not None:
            q = parse_qs(form, keep_blank_values=True)
            mark = q.get("as", ["?"])[0]
            n = set_mark(numbers(q.get("ids", [])), mark) if mark in ("", *MARKS) else 0
            said = "Nothing was marked." if not n else f"Marked as {mark}." if mark else "The mark is taken back."
            return self.send(200, PAGE.format(f'<p>{said}</p><p><a href="{base}">Back to the letters</a></p>'))
        if len(parts) == 4 and parts[2] == "open" and form is None:
            found = opened(full, parts[3])
            if found:
                return self.send(200, found)
        return self.send(404, NOTHING)

    def do_GET(self) -> None:
        if self.command == "HEAD":                      # a look at the headers never reads or sends a letter
            return self.send(200, "")
        self.handle_one(None)

    do_HEAD = do_GET

    def do_POST(self) -> None:
        size = int(self.headers.get("Content-Length") or 0)
        if size > MAX_BODY:
            return self.send(413, PAGE.format("<p>That is more than this small machine can take at once. Nothing was sent; please send it in parts.</p>"))
        self.handle_one(self.rfile.read(size).decode("utf-8", errors="replace"))

    def log_request(self, code="-", size="-") -> None:
        place = "rose" if self.path.startswith("/rose/") and str(getattr(code, "value", code)) != "404" else "elsewhere"
        print(f"{self.command} {place} {getattr(code, 'value', code)} from {self.headers.get('X-Forwarded-For', '-')} "
              f"agent={self.headers.get('User-Agent', '-')[:120]!r}", flush=True)

    def log_message(self, *args) -> None:
        pass


def main(argv: list[str]) -> int:
    os.umask(0o077)
    action = argv[0] if argv else ""
    if action == "serve":
        ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
    result = {"put": lambda: put(json.load(sys.stdin)), "take": take, "read": read, "done": lambda: done([int(x) for x in argv[1:]]),
              "passed": lambda: passed([int(x) for x in argv[1:]]), "remove": lambda: remove([int(x) for x in argv[1:]]),
              "empty": lambda: empty([int(x) for x in argv[1:]])}.get(action)
    if not result:
        print(__doc__.strip())
        return 2
    print(json.dumps(result(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
