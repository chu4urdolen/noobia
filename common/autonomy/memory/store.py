"""One continuity database per Noob: memory.db (HARNESS.md, AUTONOMOUS_NOOBS.md section 7).

Everything a Noob remembers lives in one SQLite file on their own machine:

  notes          personal notes (7.2), the same schema as notes.py, with FTS5 search
  life_story     the rolling life story (7.3): Life so far, Yesterday, checkpoint
  life_history   which notes each consolidated day used (repair and audit)
  journal        the daily journal for Argus (7.1), with Argus's collection marks
  conversation   the agent's short-term memory (summary and recent turns)
  meta           schema version and what was migrated

A life-story commit and the processed marks on its notes happen in one
transaction, so a crash can never split them.

import_legacy() copies a Noob's older files (notes.db, lifestory.json,
JOURNAL.md, conversation.json) in, idempotently, and never deletes them.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid

SCHEMA_VERSION = 1
SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
    id TEXT PRIMARY KEY, ts REAL NOT NULL, text TEXT NOT NULL,
    tags TEXT DEFAULT '', processed INTEGER DEFAULT 0);
CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(id UNINDEXED, text, tags, content='notes', content_rowid='rowid');
CREATE TRIGGER IF NOT EXISTS notes_ai AFTER INSERT ON notes BEGIN
    INSERT INTO notes_fts(rowid, id, text, tags) VALUES (new.rowid, new.id, new.text, new.tags); END;
CREATE TRIGGER IF NOT EXISTS notes_ad AFTER DELETE ON notes BEGIN
    INSERT INTO notes_fts(notes_fts, rowid, id, text, tags) VALUES('delete', old.rowid, old.id, old.text, old.tags); END;
CREATE TABLE IF NOT EXISTS life_story (
    id INTEGER PRIMARY KEY CHECK (id = 1), life_so_far TEXT NOT NULL DEFAULT '',
    yesterday TEXT NOT NULL DEFAULT '', last_checkpoint_day TEXT NOT NULL DEFAULT '',
    timezone TEXT NOT NULL DEFAULT '', updated_at REAL);
CREATE TABLE IF NOT EXISTS life_history (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, note_ids TEXT NOT NULL,
    late INTEGER NOT NULL DEFAULT 0, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS journal (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, title TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL, collected INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS conversation (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class MemoryStore:
    def __init__(self, path: str | Path, readonly: bool = False):
        self.path = Path(path)
        self.readonly = readonly
        if not readonly:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with self._db() as db:
                db.executescript(SCHEMA)
                db.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('schema', ?)", (str(SCHEMA_VERSION),))
            os.chmod(self.path, 0o600)

    def _db(self) -> sqlite3.Connection:
        if self.readonly:
            db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, timeout=10)
        else:
            db = sqlite3.connect(self.path, timeout=10)
            db.execute("PRAGMA journal_mode=WAL")
        db.row_factory = sqlite3.Row
        return db

    # -- notes (7.2) --------------------------------------------------------------------------
    def add_note(self, text: str, tags: str = "", note_id: str | None = None, ts: float | None = None) -> str:
        nid = note_id or f"note-{int(time.time())}-{uuid.uuid4().hex[:6]}"
        with self._db() as db:
            db.execute("INSERT INTO notes (id, ts, text, tags, processed) VALUES (?, ?, ?, ?, 0)",
                       (nid, ts or time.time(), text.strip(), tags.strip()))
        return nid

    def notes(self, pending_only: bool = False, limit: int | None = None, newest_first: bool = False) -> list[dict]:
        sql = "SELECT id, ts, text, tags, processed FROM notes" + (" WHERE processed = 0" if pending_only else "")
        sql += " ORDER BY ts DESC" if newest_first else " ORDER BY ts"
        if limit:
            sql += f" LIMIT {int(limit)}"
        with self._db() as db:
            return [dict(r) for r in db.execute(sql)]

    def search(self, query: str, limit: int = 20) -> list[dict]:
        words = " ".join(f'"{w}"' for w in re.findall(r"\w+", query)) or '""'
        with self._db() as db:
            return [dict(r) for r in db.execute(
                "SELECT n.id, n.ts, n.text, n.tags, n.processed FROM notes_fts f JOIN notes n ON n.rowid = f.rowid "
                "WHERE notes_fts MATCH ? ORDER BY rank LIMIT ?", (words, limit))]

    # -- life story (7.3) ----------------------------------------------------------------------
    def life_story(self) -> dict | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM life_story WHERE id = 1").fetchone()
            if row is None:
                return None
            history = [{"day": h["day"], "note_ids": json.loads(h["note_ids"]), "late": bool(h["late"]), "at": h["at"]}
                       for h in db.execute("SELECT * FROM life_history ORDER BY seq")]
        return {"life_so_far": row["life_so_far"], "yesterday": row["yesterday"],
                "last_checkpoint_day": row["last_checkpoint_day"], "timezone": row["timezone"],
                "updated_at": row["updated_at"], "history": history}

    def commit_day(self, life_so_far: str, yesterday: str, day: str, note_ids: list[str],
                   timezone: str = "", late: bool = False, history_day: str | None = None) -> None:
        """Life story + its history row + the processed marks, in one transaction.

        `day` is the checkpoint; `history_day` (default `day`) is the day the notes belong to,
        which differs only when late notes for an earlier day are reconciled."""
        now = time.time()
        with self._db() as db:
            db.execute("INSERT INTO life_story (id, life_so_far, yesterday, last_checkpoint_day, timezone, updated_at) "
                       "VALUES (1, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET life_so_far = excluded.life_so_far, "
                       "yesterday = excluded.yesterday, last_checkpoint_day = excluded.last_checkpoint_day, "
                       "timezone = excluded.timezone, updated_at = excluded.updated_at",
                       (life_so_far, yesterday, day, timezone, now))
            db.execute("INSERT INTO life_history (day, note_ids, late, at) VALUES (?, ?, ?, ?)",
                       (history_day or day, json.dumps(note_ids), int(late), now))
            db.executemany("UPDATE notes SET processed = 1 WHERE id = ?", [(i,) for i in note_ids])

    def mark_processed(self, note_ids: list[str]) -> int:
        with self._db() as db:
            return sum(db.execute("UPDATE notes SET processed = 1 WHERE id = ? AND processed = 0", (i,)).rowcount
                       for i in note_ids)

    # -- journal (7.1) ----------------------------------------------------------------------------
    def journal_add(self, text: str, title: str = "", ts: float | None = None) -> int:
        with self._db() as db:
            return db.execute("INSERT INTO journal (ts, title, text) VALUES (?, ?, ?)",
                              (ts or time.time(), title, text.strip())).lastrowid

    def journal(self, uncollected_only: bool = False) -> list[dict]:
        with self._db() as db:
            return [dict(r) for r in db.execute(
                "SELECT * FROM journal" + (" WHERE collected = 0" if uncollected_only else "") + " ORDER BY seq")]

    def journal_collected(self, upto_seq: int) -> int:
        """Argus acknowledged entries up to seq: mark them (entries added meanwhile stay uncollected)."""
        with self._db() as db:
            return db.execute("UPDATE journal SET collected = 1 WHERE seq <= ? AND collected = 0", (upto_seq,)).rowcount

    # -- conversation (the agent's short-term memory) -------------------------------------------------
    def conversation(self, key: str = "agent") -> dict | None:
        with self._db() as db:
            row = db.execute("SELECT value FROM conversation WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else None

    def set_conversation(self, value: dict, key: str = "agent") -> None:
        with self._db() as db:
            db.execute("INSERT INTO conversation (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT(key) DO UPDATE "
                       "SET value = excluded.value, updated_at = excluded.updated_at", (key, json.dumps(value), time.time()))

    # -- migration from the older files -----------------------------------------------------------
    def import_legacy(self, memory_dir: str | Path | None = None, conversation_json: str | Path | None = None) -> dict:
        """Copy notes.db, lifestory.json, JOURNAL.md, and conversation.json in; idempotent; deletes nothing."""
        report = {"notes": 0, "life_story": False, "journal": 0, "conversation": False}
        root = Path(memory_dir) if memory_dir else None
        if root and (root / "notes.db").is_file() and (root / "notes.db").resolve() != self.path.resolve():
            old = sqlite3.connect(f"file:{root / 'notes.db'}?mode=ro", uri=True, timeout=10)
            rows = old.execute("SELECT id, ts, text, tags, processed FROM notes").fetchall()
            with self._db() as db:
                for r in rows:
                    report["notes"] += db.execute("INSERT OR IGNORE INTO notes (id, ts, text, tags, processed) "
                                                  "VALUES (?, ?, ?, ?, ?)", tuple(r)).rowcount
        if root and (root / "lifestory.json").is_file() and self.life_story() is None:
            state = json.loads((root / "lifestory.json").read_text(encoding="utf-8"))
            with self._db() as db:
                db.execute("INSERT INTO life_story (id, life_so_far, yesterday, last_checkpoint_day, timezone, updated_at) "
                           "VALUES (1, ?, ?, ?, ?, ?)", (state.get("life_so_far", ""), state.get("yesterday", ""),
                                                         state.get("last_checkpoint_day", ""), state.get("timezone", ""),
                                                         state.get("updated_at")))
                for h in state.get("history", []):
                    db.execute("INSERT INTO life_history (day, note_ids, late, at) VALUES (?, ?, ?, ?)",
                               (h["day"], json.dumps(h.get("note_ids", [])), int(bool(h.get("late"))), h.get("at") or 0))
            report["life_story"] = True
        if root and (root / "JOURNAL.md").is_file() and not self.journal():
            text = (root / "JOURNAL.md").read_text(encoding="utf-8", errors="replace")
            for part in re.split(r"(?m)^##\s+", text)[1:]:
                title, _, body = part.partition("\n")
                if body.strip():
                    self.journal_add(body, title=title.strip(), ts=_title_time(title))
                    report["journal"] += 1
        if conversation_json and Path(conversation_json).is_file() and self.conversation() is None:
            self.set_conversation(json.loads(Path(conversation_json).read_text(encoding="utf-8")))
            report["conversation"] = True
        with self._db() as db:
            db.execute("INSERT INTO meta (key, value) VALUES ('imported', ?) ON CONFLICT(key) DO UPDATE SET value = "
                       "excluded.value", (json.dumps({"at": time.time(), **report}),))
        return report


def _title_time(title: str) -> float | None:
    from datetime import datetime
    match = re.search(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?", title)
    if not match:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(match.group(0), fmt).timestamp()
        except ValueError:
            continue
    return None
