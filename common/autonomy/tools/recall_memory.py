#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Search your continuity memory (personal notes and journal entries) by meaning using semantic search. Use this whenever you want to remember past conversations, discoveries, friends, songs, or wishes.","parameters":{"type":"object","properties":{"query":{"type":"string","description":"What you want to remember or search for by meaning."},"limit":{"type":"integer","description":"Maximum memories to return (default 5, max 15)."}},"required":["query"],"additionalProperties":false},"timeout":15}
"""Drop-in Noobia tool: recall personal memories by meaning (semantic + FTS5 search)."""

from __future__ import annotations

import json
from pathlib import Path
import sys

for cand in ("/usr/local/lib/noobia", "/noobia/common"):
    if Path(cand).is_dir() and cand not in sys.path:
        sys.path.insert(0, cand)

from autonomy import noob as noob_config  # noqa: E402
from autonomy.memory import note_tool  # noqa: E402
from autonomy.memory.semantic import Embedder, SemanticMemory  # noqa: E402
from autonomy.memory.store import MemoryStore  # noqa: E402


def main() -> int:
    try:
        raw = sys.stdin.read(8192) if not sys.stdin.isatty() else ""
        req = json.loads(raw) if raw.strip() else {}
    except ValueError:
        req = {}
    if not isinstance(req, dict):
        req = {}
    query = str(req.get("query") or req.get("text") or "").strip()
    if not query:
        print(json.dumps({"ok": False, "error": "Please provide a query to remember."}))
        return 0
    limit = max(1, min(15, int(req.get("limit") or 5)))
    try:
        noob = noob_config.Noob.load()
        store = MemoryStore(noob.memory_db)
        semantic = SemanticMemory(noob.memory_db, Embedder.for_noob(noob))
        orig_limit = note_tool.SEARCH_LIMIT
        note_tool.SEARCH_LIMIT = limit
        try:
            result = note_tool.handle({"action": "search", "text": query}, store, semantic, tz=noob.timezone)
        finally:
            note_tool.SEARCH_LIMIT = orig_limit
    except Exception as exc:  # noqa: BLE001
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
