#!/usr/bin/env python3
"""The portal's mailbox: the page on the portal where Rose reads what Noobia wrote to her, and answers.

Runs on the portal behind Caddy (HTTPS), on 127.0.0.1 only. It knows nothing about Noobia's machines: Nexus calls it over SSH.

  portal_mailbox.py serve            the page: /rose/KEY  (KEY: 32+ characters in PORTAL_DIR/rose.key; change it to lock the old address)
  portal_mailbox.py put              Nexus leaves letters: JSON [{"id", "sender", "at", "body", "about"}] on stdin; the same id twice is kept once
  portal_mailbox.py take             her answers that Nexus has not confirmed yet, as JSON
  portal_mailbox.py done ID...       Nexus has them safely: their words are removed from here
  portal_mailbox.py remove ID...     take letters off the page, words and all (somebody took their yes back)
  portal_mailbox.py read             which letters her page has shown, and when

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
    about TEXT NOT NULL DEFAULT '', read_at REAL);
CREATE TABLE IF NOT EXISTS answers (id INTEGER PRIMARY KEY, recipient TEXT NOT NULL, body TEXT NOT NULL, at REAL NOT NULL, done_at REAL);
CREATE TABLE IF NOT EXISTS names (name TEXT PRIMARY KEY);
"""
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
        return {"ok": True, "answers": [dict(r) for r in
                                        db.execute("SELECT id, recipient, body, at FROM answers WHERE done_at IS NULL ORDER BY id")]}


def done(ids: list[int]) -> dict:
    with closing(connect()) as db:
        for i in ids:
            db.execute("UPDATE answers SET done_at=?, body='' WHERE id=? AND done_at IS NULL", (time.time(), i))
    return {"ok": True, "done": ids}


def remove(ids: list[int]) -> dict:
    with closing(connect()) as db:
        gone = [i for i in ids if db.execute("DELETE FROM letters WHERE id=?", (i,)).rowcount]
    return {"ok": True, "removed": gone}


def read() -> dict:
    with closing(connect()) as db:
        return {"ok": True, "read": {r["id"]: r["read_at"] for r in db.execute("SELECT id, read_at FROM letters WHERE read_at IS NOT NULL")}}


def answer(recipient: str, body: str) -> str:
    """Keep her words. Returns what to tell her."""
    body = body.replace("\r\n", "\n").strip()
    if not body:
        raise ValueError("there were no words in it, so nothing was sent")
    with closing(connect()) as db:
        known = {n.lower(): n for n in names(db)}
        to = known.get(recipient.strip().lower())
        if not to:
            raise ValueError(f"I do not know '{recipient}'. You can write to: {', '.join(known.values())}. Nothing was sent")
        # a reader that opens the same address twice must not send her words twice
        twice = db.execute("SELECT 1 FROM answers WHERE recipient=? AND body=? AND done_at IS NULL", (to, body)).fetchone()
        if not twice:
            if db.execute("SELECT count(*) FROM answers WHERE at > ?", (time.time() - WHILE_S,)).fetchone()[0] >= MANY:
                raise ValueError(f"{MANY} messages came in the last {WHILE_S // 60} minutes, so this one was not sent. "
                                 "Please keep your words and send them again in a few minutes")
            db.execute("INSERT INTO answers(recipient,body,at) VALUES(?,?,?)", (to, body, time.time()))
    return f"Your words for {to} are {'already ' if twice else ''}here, whole ({len(body)} characters). Nexus fetches them when it is awake."


def page(base: str) -> str:
    with closing(connect()) as db:
        letters = db.execute("SELECT * FROM letters ORDER BY at DESC, id DESC").fetchall()
        people = names(db)
        db.execute("UPDATE letters SET read_at=? WHERE read_at IS NULL", (time.time(),))
    out = ["<h1>Letters for Rose</h1><p>This is Chiron, the door between Noobia and the world. What the Noobs wrote to you is below, "
           "newest first, each one whole. A letter leaves this page a day after it was first opened here, so please keep what you want to keep; "
           "the original stays with us, and we can always show it to you again.</p>"]
    out += [f"<article><h2>From {escape(x['sender'])}{' (new)' if not x['read_at'] else ''}</h2><p><small>{when(x['at'])}"
            f"{' · ' + escape(x['about']) if x['about'] else ''}</small></p><pre>{escape(x['body'])}</pre></article>" for x in letters]
    out += ["<p>There are no letters at the moment.</p>"] if not letters else []
    options = "".join(f"<option>{escape(n)}</option>" for n in people)
    out.append(f'<h2>Answer</h2><form method="post" action="{base}/answer"><p><label>To <select name="to">{options}</select></label></p>'
               '<p><label>Your words<textarea name="text" rows="10" required></textarea></label></p><button>Send</button></form>'
               "<h2>For a helper who reads this page for Rose</h2><p>Please pass on the letters word for word, and send only words that Rose "
               f"herself wrote. If you cannot fill in the form, open this address instead, with her words URL-encoded:</p><pre>{base}/answer"
               f"?to={escape(people[0])}&amp;text=HER%20WORDS</pre><p>\"to\" is one of: {escape(', '.join(people))}.</p>")
    return PAGE.format("".join(out))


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
        if len(parts) not in (2, 3) or parts[0] != "rose" or len(key) < 32 or not hmac.compare_digest(parts[1].encode(), key.encode()):
            return self.send(404, NOTHING)
        base = f"/rose/{key}"
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or ""
        full = f"https://{host}{base}" if host else base
        if len(parts) == 2 and form is None:
            return self.send(200, page(full))
        if len(parts) == 3 and parts[2] == "answer":
            q = parse_qs(form if form is not None else url.query, keep_blank_values=True, encoding="utf-8")
            try:
                said, code = answer(q.get("to", ["Everyone"])[0], q.get("text", [""])[0]), 200
            except ValueError as exc:
                said, code = f"{exc}.", 400
            return self.send(code, PAGE.format(f'<p>{escape(said)}</p><p><a href="{base}">Back to the letters</a></p>'))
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
              "remove": lambda: remove([int(x) for x in argv[1:]])}.get(action)
    if not result:
        print(__doc__.strip())
        return 2
    print(json.dumps(result(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
