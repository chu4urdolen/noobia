#!/usr/bin/env python3
"""A Noob's personal-notes tool (AUTONOMOUS_NOOBS.md 7.2), on their one memory.db.

The agent sends one JSON object on stdin and gets one JSON object back:

    {"action": "write", "text": "...", "tags": "a,b"}  -> {"ok": true, "id": "note-...", "message": "Note saved to memory"}
    {"action": "search", "text": "query"}              -> {"ok": true, "mode": "meaning", "results": [
                                                            {"id", "when", "text", "tags", "kind", "similarity"?}, ...]}

Search is by meaning (semantic.py: embeddings from the Noob's private Nexus/local
service, fused with word search), over notes and journal entries. If the embedding
service is away it searches by words and says so in "note". Writing never waits on it
for long and never fails because of it.

The database comes from the Noob's one config (noob.py), so every Noob uses this same tool.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import noob as noob_config  # type: ignore
    from store import MemoryStore  # type: ignore
    from semantic import Embedder, SemanticMemory  # type: ignore
else:
    from .. import noob as noob_config
    from .store import MemoryStore
    from .semantic import Embedder, SemanticMemory

SEARCH_LIMIT = 5


def _when(ts: float, tz: str | None) -> str:
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        return datetime.fromtimestamp(ts, ZoneInfo(tz) if tz else None).strftime("%Y-%m-%d %H:%M")
    except Exception:  # noqa: BLE001 - a missing tz database must not break recall
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))


def handle(request: dict, store: MemoryStore, semantic: SemanticMemory | None = None,
           tz: str | None = None) -> dict:
    action = request.get("action", "write")
    text = str(request.get("text", "")).strip()
    if not text:
        return {"ok": False, "error": "Missing action or text"}
    if action == "write":
        nid = store.add_note(text, tags=str(request.get("tags", "")).strip())
        out = {"ok": True, "id": nid, "message": "Note saved to memory"}
        if semantic is not None and not semantic.index_new():
            out["message"] += " (searchable by words now, by meaning once Nexus answers)"
        return out
    if action == "search":
        if semantic is None:
            found = {"mode": "words", "results": [dict(r, kind="note") for r in store.search(text, limit=SEARCH_LIMIT)]}
        else:
            found = semantic.search(text, limit=SEARCH_LIMIT)
        results = [{k: v for k, v in (("id", r["id"]), ("when", _when(r["ts"], tz)), ("text", r["text"]),
                                      ("tags", r["tags"]), ("kind", r["kind"]),
                                      ("similarity", r.get("similarity"))) if v not in (None, "")}
                   for r in found["results"]]
        out = {"ok": True, "mode": found["mode"], "results": results}
        if found.get("note"):
            out["note"] = found["note"]
        if not results:
            out["message"] = "Nothing in your memory matches that yet."
        return out
    return {"ok": False, "error": f"Unknown action {action!r} (write or search)"}


def main() -> int:
    try:
        request = json.load(sys.stdin)
    except ValueError:
        request = {}
    try:
        noob = noob_config.Noob.load()
        store = MemoryStore(noob.memory_db)
        semantic = SemanticMemory(noob.memory_db, Embedder.for_noob(noob))
        result = handle(request if isinstance(request, dict) else {}, store, semantic, tz=noob.timezone)
    except Exception as exc:  # noqa: BLE001 - the agent gets an honest error, never a traceback
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
