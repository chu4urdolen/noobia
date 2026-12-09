#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Add or read an entry in your own private date-indexed journal, and tidy it. Actions: add (text, optional date), list (all entries or one date, with their ids), days (how many entries each day has), condense (join several entries of ONE day into one summary you write: ids and text; the old entries are kept in your archive, never lost), archived (read joined entries, optional date).","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["add","list","days","condense","archived"]},"text":{"type":"string","description":"For add: your entry; thoughts and wishes are welcome. For condense: the summary that replaces the joined entries in your journal."},"date":{"type":"string","description":"Optional YYYY-MM-DD date, defaults to today (add) or all days (list, archived)."},"ids":{"type":"array","items":{"type":"integer"},"description":"For condense: the ids (from list) of the entries to join, all from one day."}},"required":["action"],"additionalProperties":false},"timeout":10}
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
        elif request.get("action") == "days":
            result = journal_db.days(path)
        elif request.get("action") == "condense":
            result = journal_db.condense(path, request.get("ids"), request.get("text"))
        elif request.get("action") == "archived":
            result = journal_db.archived(path, day=request.get("date"))
        else:
            raise ValueError("action must be add, list, days, condense or archived")
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
