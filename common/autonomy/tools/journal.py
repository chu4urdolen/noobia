#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Add or read an entry in your own private date-indexed journal.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["add","list"]},"text":{"type":"string","description":"Your own journal entry; thoughts and wishes are welcome."},"date":{"type":"string","description":"Optional YYYY-MM-DD date, defaults to today."}},"required":["action"],"additionalProperties":false},"timeout":10}
"""Drop-in agent tool for the common private journal."""

import json
import os
from pathlib import Path
import sqlite3
import sys

for candidate in (Path(os.environ.get("NOOBIA", "/noobia")) / "common" / "autonomy",
                  Path("/usr/local/lib/noobia/autonomy")):
    if candidate.is_dir():
        sys.path.insert(0, str(candidate))
import journal_db  # type: ignore  # noqa: E402


def main():
    try:
        request = json.loads(sys.stdin.read(110_000))
        if not isinstance(request, dict):
            raise ValueError("expected a JSON object")
        path = journal_db.journal_path()
        if request.get("action") == "add":
            result = journal_db.add(path, request.get("text"), request.get("date"))
        elif request.get("action") == "list":
            result = journal_db.entries(path, day=request.get("date"))
        else:
            raise ValueError("action must be add or list")
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
