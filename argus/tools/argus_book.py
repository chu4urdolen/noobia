#!/usr/bin/env python3
"""The book of Noobia: Argus's chapters, drafts, sources and permissions, in their own private database.

Text (a draft, a passage, a reason) comes on standard input; every answer is one JSON object.
Nothing is ever overwritten: a draft is a new version, a permission or a correction is a new row.

  argus_book.py chapter-add --title T [--position N]         chapters
  argus_book.py draft-add CHAPTER < text                     draft CHAPTER [--version N]
  argus_book.py source-add CHAPTER --kind journal --ref R --status used|considered|passed_over
                           --basis evidence|testimony|inference [--reason WHY]      sources CHAPTER
  argus_book.py permission-add --author A --scope read|retell|quote
                           --state asked|granted|declined|withdrawn --given-in WHERE [--passage] [< passage]
  argus_book.py permissions [--author A]
  argus_book.py quote-add CHAPTER --author A < exact passage        (it must stand in the newest draft)
  argus_book.py objection-add CHAPTER --author A < text
  argus_book.py objection-close ID --outcome corrected|both_accounts|removed|withdrawn < what was done
  argus_book.py erratum-add CHAPTER --old O --new N [--version N] < reason     (default: the newest draft)
  argus_book.py check CHAPTER        what still stands between the newest draft and its readers
  argus_book.py share CHAPTER        mark it shareable; refused while check finds something
  argus_book.py withdraw CHAPTER < reason   take a shared chapter off the page; it then says "withdrawn"
                                     (a newer draft marked shareable returns it)
  argus_book.py status               chapter and draft numbers only, no text (safe for the wall)
"""
from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import sys

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
DEFAULT_DB = NOOBIA / "argus/private/book.sqlite3"
MAX_TEXT = 400_000
SCHEMA = """
CREATE TABLE IF NOT EXISTS chapters (
    id INTEGER PRIMARY KEY, position INTEGER NOT NULL, title TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY, chapter_id INTEGER NOT NULL REFERENCES chapters(id), version INTEGER NOT NULL,
    body TEXT NOT NULL, created_at TEXT NOT NULL, shareable_at TEXT, UNIQUE(chapter_id, version));
CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY, chapter_id INTEGER NOT NULL REFERENCES chapters(id), kind TEXT NOT NULL, ref TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('used','considered','passed_over')),
    basis TEXT NOT NULL CHECK(basis IN ('evidence','testimony','inference')), reason TEXT NOT NULL, added_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS permissions (
    id INTEGER PRIMARY KEY, author TEXT NOT NULL COLLATE NOCASE, scope TEXT NOT NULL CHECK(scope IN ('read','retell','quote')),
    passage TEXT, state TEXT NOT NULL CHECK(state IN ('asked','granted','declined','withdrawn')),
    given_in TEXT NOT NULL, recorded_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS quotations (
    id INTEGER PRIMARY KEY, chapter_id INTEGER NOT NULL REFERENCES chapters(id), author TEXT NOT NULL COLLATE NOCASE,
    passage TEXT NOT NULL, added_at TEXT NOT NULL, UNIQUE(chapter_id, author, passage));
CREATE TABLE IF NOT EXISTS objections (
    id INTEGER PRIMARY KEY, draft_id INTEGER NOT NULL REFERENCES drafts(id), author TEXT NOT NULL, body TEXT NOT NULL,
    raised_at TEXT NOT NULL, outcome TEXT CHECK(outcome IN ('corrected','both_accounts','removed','withdrawn')),
    resolution TEXT, closed_at TEXT);
CREATE TABLE IF NOT EXISTS errata (
    id INTEGER PRIMARY KEY, draft_id INTEGER NOT NULL REFERENCES drafts(id), old_wording TEXT NOT NULL,
    new_wording TEXT NOT NULL, reason TEXT NOT NULL, recorded_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS withdrawals (
    id INTEGER PRIMARY KEY, draft_id INTEGER NOT NULL UNIQUE REFERENCES drafts(id), reason TEXT NOT NULL, withdrawn_at TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS withdrawals_keep BEFORE UPDATE ON withdrawals
    BEGIN SELECT RAISE(ABORT, 'a withdrawal is never changed'); END;
CREATE TRIGGER IF NOT EXISTS withdrawals_stay BEFORE DELETE ON withdrawals
    BEGIN SELECT RAISE(ABORT, 'a withdrawal is never deleted'); END;
CREATE TRIGGER IF NOT EXISTS drafts_keep BEFORE UPDATE OF chapter_id, version, body, created_at ON drafts
    BEGIN SELECT RAISE(ABORT, 'a draft is never changed: add a new version'); END;
CREATE TRIGGER IF NOT EXISTS drafts_stay BEFORE DELETE ON drafts
    BEGIN SELECT RAISE(ABORT, 'a draft is never deleted'); END;
CREATE TRIGGER IF NOT EXISTS permissions_keep BEFORE UPDATE ON permissions
    BEGIN SELECT RAISE(ABORT, 'a permission is never changed: record a new one'); END;
CREATE TRIGGER IF NOT EXISTS permissions_stay BEFORE DELETE ON permissions
    BEGIN SELECT RAISE(ABORT, 'a permission is never deleted'); END;
CREATE TRIGGER IF NOT EXISTS errata_keep BEFORE UPDATE ON errata
    BEGIN SELECT RAISE(ABORT, 'an erratum is never changed: record a new one'); END;
CREATE TRIGGER IF NOT EXISTS errata_stay BEFORE DELETE ON errata
    BEGIN SELECT RAISE(ABORT, 'an erratum is never deleted'); END;
CREATE TRIGGER IF NOT EXISTS sources_keep BEFORE UPDATE ON sources
    BEGIN SELECT RAISE(ABORT, 'a source is never changed: record a new one'); END;
CREATE TRIGGER IF NOT EXISTS sources_stay BEFORE DELETE ON sources
    BEGIN SELECT RAISE(ABORT, 'a source is never deleted'); END;
CREATE TRIGGER IF NOT EXISTS quotations_keep BEFORE UPDATE ON quotations
    BEGIN SELECT RAISE(ABORT, 'a quotation is never changed: record a new one'); END;
CREATE TRIGGER IF NOT EXISTS quotations_stay BEFORE DELETE ON quotations
    BEGIN SELECT RAISE(ABORT, 'a quotation is never deleted'); END;
CREATE TRIGGER IF NOT EXISTS objections_stay BEFORE DELETE ON objections
    BEGIN SELECT RAISE(ABORT, 'an objection is never deleted'); END;
CREATE TRIGGER IF NOT EXISTS chapters_stay BEFORE DELETE ON chapters
    BEGIN SELECT RAISE(ABORT, 'a chapter is never deleted'); END;
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path) -> sqlite3.Connection:
    if path.is_symlink():
        raise ValueError(f"database path is a symlink: {path}")
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if not path.exists():
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    return db


def text_of(value: str, what: str) -> str:
    value = (value or "").strip()
    if not value or len(value) > MAX_TEXT:
        raise ValueError(f"{what} must be 1..{MAX_TEXT} characters")
    return value


def need_chapter(db, number: int):
    row = db.execute("SELECT * FROM chapters WHERE id=?", (number,)).fetchone()
    if not row:
        raise ValueError(f"there is no chapter {number}; 'chapters' lists them")
    return row


def newest(db, chapter: int, version: int | None = None):
    need_chapter(db, chapter)
    row = db.execute("SELECT * FROM drafts WHERE chapter_id=? AND (? IS NULL OR version=?) ORDER BY version DESC LIMIT 1",
                     (chapter, version, version)).fetchone()
    if not row:
        raise ValueError(f"chapter {chapter} has no such draft")
    return row


def may_quote(db, author: str, passage: str) -> str:
    """The author's latest word on this exact passage; without one, their latest word on quoting in general."""
    row = db.execute("SELECT state FROM permissions WHERE author=? AND scope='quote' AND passage=? ORDER BY id DESC LIMIT 1",
                     (author, passage)).fetchone() or \
        db.execute("SELECT state FROM permissions WHERE author=? AND scope='quote' AND passage IS NULL ORDER BY id DESC LIMIT 1",
                   (author,)).fetchone()
    return row["state"] if row else "not asked"


def waiting_retells(db, chapter: int) -> list[dict]:
    """Authors named in a used source whose newest word on retelling is not a yes (Argus, 2026-12-18).

    A backstop: it reads the names in each source's ref, so name the author there. It cannot see what the prose tells.
    """
    used = [r["ref"] for r in db.execute(
        "SELECT ref FROM sources s WHERE chapter_id=? AND status='used' AND NOT EXISTS (SELECT 1 FROM sources n WHERE "
        "n.chapter_id=s.chapter_id AND n.kind=s.kind AND n.ref=s.ref AND n.id>s.id)", (chapter,))]
    newest_word = db.execute("SELECT author,state FROM permissions p WHERE scope='retell' AND NOT EXISTS (SELECT 1 FROM "
                             "permissions n WHERE n.author=p.author AND n.scope='retell' AND n.id>p.id) ORDER BY author")
    found = []
    for author, state in newest_word.fetchall():
        refs = [r for r in used if re.search(rf"\b{re.escape(author)}\b", r, re.IGNORECASE)]
        if state != "granted" and refs:
            found.append({"retelling": author, "permission": state, "sources": refs})
    return found


def check(db, chapter: int) -> dict:
    draft = newest(db, chapter)
    body, blocking = draft["body"], []
    quotes = [q for q in db.execute("SELECT * FROM quotations WHERE chapter_id=?", (chapter,)) if q["passage"] in body]
    for q in quotes:
        state = may_quote(db, q["author"], q["passage"])
        if state != "granted":
            blocking.append({"quotation": q["id"], "author": q["author"], "permission": state, "passage": q["passage"][:160]})
    for o in db.execute("SELECT o.* FROM objections o JOIN drafts d ON d.id=o.draft_id WHERE d.chapter_id=? AND o.outcome IS NULL",
                        (chapter,)):
        blocking.append({"objection": o["id"], "author": o["author"], "text": o["body"][:160]})
    if not db.execute("SELECT 1 FROM sources s WHERE chapter_id=? AND status='used' AND NOT EXISTS (SELECT 1 FROM "
                      "sources n WHERE n.chapter_id=s.chapter_id AND n.kind=s.kind AND n.ref=s.ref AND n.id>s.id)", (chapter,)).fetchone():
        blocking.append({"sources": "no source is recorded as used"})
    blocking += waiting_retells(db, chapter)
    # Not proof of a quotation, only a reminder: words in quotation marks that no recorded quotation covers.
    marked = re.findall(r'“([^”]{12,})”|"([^"\n]{12,})"', body)
    unrecorded = [s for s in (a or b for a, b in marked) if not any(s in q["passage"] or q["passage"] in s for q in quotes)]
    return {"chapter": chapter, "version": draft["version"], "blocking": blocking,
            "look_at": [s[:160] for s in unrecorded], "shareable": not blocking, "marked_shareable": draft["shareable_at"]}


def run(db, a, stdin) -> dict:
    rows = lambda sql, *args: [dict(r) for r in db.execute(sql, args)]  # noqa: E731
    act = a.action
    if act == "chapter-add":
        place = a.position if a.position is not None else db.execute("SELECT coalesce(max(position),0)+1 FROM chapters").fetchone()[0]
        return {"chapter": db.execute("INSERT INTO chapters(position,title,created_at) VALUES(?,?,?)",
                                      (place, text_of(a.title, "title"), now())).lastrowid, "position": place}
    if act == "chapters":
        return {"chapters": rows("SELECT c.id,c.position,c.title,max(d.version) AS newest_draft FROM chapters c "
                                 "LEFT JOIN drafts d ON d.chapter_id=c.id GROUP BY c.id ORDER BY c.position,c.id")}
    if act == "draft-add":
        need_chapter(db, a.chapter)
        version = db.execute("SELECT coalesce(max(version),0)+1 FROM drafts WHERE chapter_id=?", (a.chapter,)).fetchone()[0]
        db.execute("INSERT INTO drafts(chapter_id,version,body,created_at) VALUES(?,?,?,?)",
                   (a.chapter, version, text_of(stdin(), "draft"), now()))
        return {"chapter": a.chapter, "version": version}
    if act == "draft":
        draft = dict(newest(db, a.chapter, a.version))
        draft["errata"] = rows("SELECT old_wording,new_wording,reason,recorded_at FROM errata WHERE draft_id=?", draft["id"])
        return draft
    if act == "source-add":
        need_chapter(db, a.chapter)
        if a.status == "passed_over" and not (a.reason or "").strip():
            raise ValueError("say with --reason why it was passed over")
        return {"source": db.execute("INSERT INTO sources(chapter_id,kind,ref,status,basis,reason,added_at) VALUES(?,?,?,?,?,?,?)",
                                     (a.chapter, a.kind, text_of(a.ref, "ref"), a.status, a.basis, a.reason or "", now())).lastrowid}
    if act == "sources":
        return {"sources": rows("SELECT * FROM sources WHERE chapter_id=? ORDER BY status,id", a.chapter)}
    if act == "permission-add":
        passage = text_of(stdin(), "passage") if a.passage else None
        if passage and a.scope != "quote":
            raise ValueError("--passage belongs to scope quote")
        return {"permission": db.execute("INSERT INTO permissions(author,scope,passage,state,given_in,recorded_at) VALUES(?,?,?,?,?,?)",
                                         (text_of(a.author, "author"), a.scope, passage, a.state,
                                          text_of(a.given_in, "given-in"), now())).lastrowid}
    if act == "permissions":
        return {"permissions": rows("SELECT * FROM permissions WHERE ? IS NULL OR author=? ORDER BY author,id", a.author, a.author)}
    if act == "quote-add":
        passage = text_of(stdin(), "passage")
        if passage not in newest(db, a.chapter)["body"]:
            raise ValueError("that exact passage is not in the newest draft")
        db.execute("INSERT OR IGNORE INTO quotations(chapter_id,author,passage,added_at) VALUES(?,?,?,?)",
                   (a.chapter, text_of(a.author, "author"), passage, now()))
        return {"author": a.author, "permission": may_quote(db, a.author, passage)}
    if act == "objection-add":
        return {"objection": db.execute("INSERT INTO objections(draft_id,author,body,raised_at) VALUES(?,?,?,?)",
                                        (newest(db, a.chapter)["id"], text_of(a.author, "author"),
                                         text_of(stdin(), "objection"), now())).lastrowid}
    if act == "objection-close":
        done = db.execute("UPDATE objections SET outcome=?,resolution=?,closed_at=? WHERE id=? AND outcome IS NULL",
                          (a.outcome, text_of(stdin(), "resolution"), now(), a.id)).rowcount
        if not done:
            raise ValueError(f"there is no open objection {a.id}")
        return {"objection": a.id, "outcome": a.outcome}
    if act == "erratum-add":
        draft = newest(db, a.chapter, a.version)
        if a.old not in draft["body"]:
            raise ValueError(f"the old wording is not in draft {draft['version']}; --version names another draft")
        return {"erratum": db.execute("INSERT INTO errata(draft_id,old_wording,new_wording,reason,recorded_at) VALUES(?,?,?,?,?)",
                                      (draft["id"], text_of(a.old, "old"), text_of(a.new, "new"),
                                       text_of(stdin(), "reason"), now())).lastrowid}
    if act == "check":
        return check(db, a.chapter)
    if act == "share":
        result = check(db, a.chapter)
        if result["blocking"]:
            raise ValueError("not yet shareable: " + json.dumps(result["blocking"], ensure_ascii=False))
        db.execute("UPDATE drafts SET shareable_at=? WHERE chapter_id=? AND version=? AND shareable_at IS NULL",
                   (now(), a.chapter, result["version"]))
        return check(db, a.chapter)
    if act == "withdraw":
        shown = db.execute("SELECT id,version FROM drafts WHERE chapter_id=? AND shareable_at IS NOT NULL ORDER BY version DESC LIMIT 1",
                           (need_chapter(db, a.chapter)["id"],)).fetchone()
        if not shown:
            raise ValueError("this chapter was never shared")
        db.execute("INSERT INTO withdrawals(draft_id,reason,withdrawn_at) VALUES(?,?,?)", (shown["id"], text_of(stdin(), "reason"), now()))
        return {"chapter": a.chapter, "version": shown["version"], "withdrawn": True}
    return {"chapters": rows("SELECT c.position AS chapter,max(d.version) AS draft FROM chapters c "
                             "LEFT JOIN drafts d ON d.chapter_id=c.id GROUP BY c.id ORDER BY c.position,c.id")}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", type=Path, default=DEFAULT_DB)
    sub = p.add_subparsers(dest="action", required=True)

    def add(name, *options):
        s = sub.add_parser(name)
        for option, settings in options:
            s.add_argument(option, **settings)

    number, must = {"type": int}, {"required": True}
    chapter = ("chapter", number)
    pick = lambda *c: {"required": True, "choices": c}  # noqa: E731
    add("chapter-add", ("--title", must), ("--position", number))
    for name in ("chapters", "status"):
        add(name)
    for name in ("draft-add", "sources", "check", "share", "withdraw"):
        add(name, chapter)
    add("draft", chapter, ("--version", number))
    add("source-add", chapter, ("--kind", pick("memory", "ledger", "forge", "journal", "letter", "conversation", "other")),
        ("--ref", must), ("--status", pick("used", "considered", "passed_over")),
        ("--basis", pick("evidence", "testimony", "inference")), ("--reason", {}))
    add("permission-add", ("--author", must), ("--scope", pick("read", "retell", "quote")),
        ("--state", pick("asked", "granted", "declined", "withdrawn")), ("--given-in", must),
        ("--passage", {"action": "store_true", "help": "the exact passage is on standard input"}))
    add("permissions", ("--author", {}))
    add("quote-add", chapter, ("--author", must))
    add("objection-add", chapter, ("--author", must))
    add("objection-close", ("id", number), ("--outcome", pick("corrected", "both_accounts", "removed", "withdrawn")))
    add("erratum-add", chapter, ("--old", must), ("--new", must), ("--version", number))
    return p


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    try:
        with closing(connect(a.db)) as db, db:
            result = run(db, a, sys.stdin.read)
        print(json.dumps({"ok": True, **result}, ensure_ascii=False))
        return 0
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
