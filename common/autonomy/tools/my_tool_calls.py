#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Read your own private list of the tools you called, newest first: when, which tool, and whether it finished. Also shows calls that were cut off and events held back so nothing is done twice. Read only: it never runs anything again. Set details to true to see what each tool answered.","parameters":{"type":"object","properties":{"limit":{"type":"integer","minimum":1,"maximum":50,"description":"How many calls to show (default 10)."},"tool":{"type":"string","description":"Only calls of this tool name."},"details":{"type":"boolean","description":"Also show the start of each tool's answer."}},"additionalProperties":false},"timeout":10}
"""Drop-in tool: a Noob reads their own action ledger (common/autonomy/agent/action_ledger.py), read-only."""

from __future__ import annotations

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

MEANING = {"ok": "done", "failed": "failed", "pending": "running or cut off",
           "ambiguous": "cut off; not repeated"}


def ledger_path() -> Path:
    """The worker's own rule: agent.worker.action_ledger, else beside the jobs folder."""
    config = json.loads(Path(os.environ.get("NOOB_CONFIG", "/etc/noobia/noob.json")).read_text(encoding="utf-8"))
    chosen = ((config.get("agent") or {}).get("worker") or {}).get("action_ledger")
    if chosen:
        return Path(chosen)
    jobs = (config.get("paths") or {}).get("jobs") or "/var/lib/noobia/agent/jobs"
    return Path(jobs).parent / "action_ledger.sqlite3"


def read(path: Path, limit: int = 10, tool: str = "", details: bool = False) -> dict:
    if not path.is_file():
        return {"ok": True, "where": str(path), "total": 0, "calls": [], "note": "No list yet: it starts with your next tool call."}
    when = lambda t: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))  # noqa: E731
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)) as db:
        where, args = ("WHERE tool = ?", [tool]) if tool else ("", [])
        total = db.execute(f"SELECT count(*) FROM action_receipts {where}", args).fetchone()[0]
        rows = db.execute(f"SELECT started_at, tool, state, finished_at, result_json FROM action_receipts {where} "
                          "ORDER BY started_at DESC LIMIT ?", [*args, limit]).fetchall()
        held = db.execute("SELECT event_id, held_at FROM held_events ORDER BY held_at DESC LIMIT 10").fetchall()
    calls = []
    for started, name, state, finished, result in rows:
        call = {"when": when(started), "tool": name, "result": MEANING.get(state, state)}
        if finished:
            call["seconds"] = round(finished - started, 1)
        if details and result:
            call["answer"] = result[:300]
        calls.append(call)
    return {"ok": True, "where": str(path), "total": total, "calls": calls,
            "held_events": [{"event": e, "since": when(t)} for e, t in held]}


def main() -> int:
    try:
        request = json.loads(sys.stdin.read(8192) or "{}")
        if not isinstance(request, dict):
            raise ValueError("expected a JSON object")
        limit = max(1, min(int(request.get("limit") or 10), 50))
        print(json.dumps(read(ledger_path(), limit, str(request.get("tool") or "").strip(), request.get("details") is True),
                         ensure_ascii=False))
        return 0
    except (OSError, ValueError, TypeError, AttributeError, sqlite3.Error) as exc:
        print(json.dumps({"ok": False, "error": f"Could not read your list: {exc}"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
