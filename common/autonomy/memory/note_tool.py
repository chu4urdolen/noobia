#!/usr/bin/env python3
"""A Noob's personal-notes tool (AUTONOMOUS_NOOBS.md 7.2), on their one memory.db.

The agent sends one JSON object on stdin and gets one JSON object back:

    {"action": "write", "text": "...", "tags": "a,b"}  -> {"ok": true, "id": "note-...", "message": "Note saved to memory"}
    {"action": "search", "text": "query"}              -> {"ok": true, "results": [{"id", "text", "tags"}, ...]}

The database comes from the Noob's one config (noob.py), so every Noob uses this same tool.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import noob as noob_config  # type: ignore
    from store import MemoryStore  # type: ignore
else:
    from .. import noob as noob_config
    from .store import MemoryStore

SEARCH_LIMIT = 5


def handle(request: dict, store: MemoryStore) -> dict:
    action = request.get("action", "write")
    text = str(request.get("text", "")).strip()
    if not text:
        return {"ok": False, "error": "Missing action or text"}
    if action == "write":
        return {"ok": True, "id": store.add_note(text, tags=str(request.get("tags", "")).strip()),
                "message": "Note saved to memory"}
    if action == "search":
        return {"ok": True, "results": [{"id": r["id"], "text": r["text"], "tags": r["tags"]}
                                        for r in store.search(text, limit=SEARCH_LIMIT)]}
    return {"ok": False, "error": f"Unknown action {action!r} (write or search)"}


def main() -> int:
    try:
        request = json.load(sys.stdin)
    except ValueError:
        request = {}
    try:
        result = handle(request if isinstance(request, dict) else {}, MemoryStore(noob_config.Noob.load().memory_db))
    except Exception as exc:  # noqa: BLE001 - the agent gets an honest error, never a traceback
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
