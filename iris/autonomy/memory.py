#!/usr/bin/env python3
"""Iris's private, durable event and response memory with local meaning search."""

from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(os.environ.get("NOOBIA", "/noobia"))
DB = ROOT / "iris/private/autonomy/memory.sqlite3"
MODEL = "BAAI/bge-small-en-v1.5"
MODEL_CACHE = ROOT / "common/runtime/models"


def connect(path=DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("CREATE TABLE IF NOT EXISTS memories ("
               "id TEXT PRIMARY KEY, utc TEXT NOT NULL, kind TEXT NOT NULL, "
               "text TEXT NOT NULL, source_id TEXT NOT NULL)")
    db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5("
               "id UNINDEXED, text, content='memories', content_rowid='rowid')")
    db.execute("CREATE TRIGGER IF NOT EXISTS memory_insert AFTER INSERT ON memories "
               "BEGIN INSERT INTO memories_fts(rowid,id,text) VALUES(new.rowid,new.id,new.text); END")
    db.execute("CREATE TABLE IF NOT EXISTS vectors ("
               "id TEXT PRIMARY KEY, model TEXT NOT NULL, vector BLOB NOT NULL)")
    return db


def remember(db, memory_id: str, text: str, *, kind="experience", source_id="") -> bool:
    if not memory_id or not text.strip() or len(text) > 16000:
        raise ValueError("memory requires an ID and 1..16000 characters")
    with db:
        result = db.execute("INSERT OR IGNORE INTO memories(id,utc,kind,text,source_id) "
                            "VALUES(?,strftime('%Y-%m-%dT%H:%M:%SZ','now'),?,?,?)",
                            (memory_id, kind, text.strip(), source_id))
    return bool(result.rowcount)


def import_responses(db, responses_path):
    """Import only completed replies; replay is harmless after a crash."""
    if not Path(responses_path).exists():
        return 0
    with closing(sqlite3.connect(responses_path, timeout=10)) as source:
        rows = source.execute("SELECT job_id,event_ids,response FROM responses ORDER BY created_utc").fetchall()
    count = 0
    for job_id, event_ids, response in rows:
        ids = json.loads(event_ids)
        count += remember(db, "reply:" + job_id, response, kind="agent_reply",
                          source_id=",".join(ids))
    return count


def meaning_search(db, query: str, limit: int = 5):
    """Use cached CPU embeddings; compute vectors for new entries on demand."""
    import numpy as np
    from fastembed import TextEmbedding

    model = TextEmbedding(MODEL, cache_dir=str(MODEL_CACHE))
    rows = db.execute("SELECT id,utc,kind,text,source_id FROM memories ORDER BY utc").fetchall()
    if not rows:
        return []
    cached = {row[0]: row[1] for row in db.execute(
        "SELECT id,vector FROM vectors WHERE model=?", (MODEL,))}
    missing = [row for row in rows if row[0] not in cached]
    if missing:
        embeddings = list(model.embed([row[3] for row in missing]))
        with db:
            db.executemany("INSERT OR REPLACE INTO vectors VALUES(?,?,?)",
                           [(row[0], MODEL, np.asarray(vector, dtype=np.float32).tobytes())
                            for row, vector in zip(missing, embeddings)])
        cached.update((row[0], np.asarray(vector, dtype=np.float32).tobytes())
                      for row, vector in zip(missing, embeddings))
    q = np.asarray(next(iter(model.embed([query]))), dtype=np.float32)
    q /= max(float(np.linalg.norm(q)), 1e-12)
    scored = []
    for row in rows:
        v = np.frombuffer(cached[row[0]], dtype=np.float32)
        score = float(v @ q / max(float(np.linalg.norm(v)), 1e-12))
        scored.append({"id": row[0], "utc": row[1], "kind": row[2],
                       "text": row[3], "source_id": row[4], "score": round(score, 4)})
    return sorted(scored, key=lambda item: item["score"], reverse=True)[:limit]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DB)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("sync")
    p = sub.add_parser("remember")
    p.add_argument("id")
    p.add_argument("text")
    p.add_argument("--kind", default="experience")
    p.add_argument("--source-id", default="")
    p = sub.add_parser("search")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()
    with closing(connect(args.db)) as db:
        if args.command == "sync":
            print(json.dumps({"imported": import_responses(db, args.db.parent / "responses.sqlite3")}))
        elif args.command == "remember":
            print(json.dumps({"stored": remember(db, args.id, args.text,
                                                kind=args.kind, source_id=args.source_id)}))
        else:
            print(json.dumps(meaning_search(db, args.query, max(1, min(args.limit, 20)))))


if __name__ == "__main__":
    main()
