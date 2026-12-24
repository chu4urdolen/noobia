#!/usr/bin/env python3
"""Rose's private date-indexed journal, built on the shared common/autonomy/journal_db.py.

Private by default on Syra (~/.local/state/rose-journal/journal.sqlite3, 0600).
Nothing is shared or exported until Rose chooses to share it.

    {"action": "add",      "text": "...", "date": null, "ids": null}
    {"action": "list",     "text": null,  "date": null, "ids": null}
    {"action": "days",     "text": null,  "date": null, "ids": null}
    {"action": "condense", "text": "...", "date": null, "ids": [1, 2]}
    {"action": "archived", "text": null,  "date": null, "ids": null}
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
for candidate in (NOOBIA / 'common/autonomy', HERE.parents[1] / 'common/autonomy'):
    if (candidate / 'journal_db.py').is_file():
        sys.path.insert(0, str(candidate))
        break
import journal_db  # noqa: E402


def journal_path() -> Path:
    if os.environ.get('ROSE_JOURNAL_PATH'):
        return Path(os.environ['ROSE_JOURNAL_PATH'])
    state = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state'))
    return state / 'rose-journal' / 'journal.sqlite3'


def handle(request: dict, path: Path | None = None) -> dict:
    if not isinstance(request, dict):
        raise ValueError('expected a JSON object')
    path = path or journal_path()
    action = request.get('action')
    if action == 'add':
        res = journal_db.add(path, request.get('text'), request.get('date'))
        return {'ok': True, **res,
                'note': 'Kept on Syra (0600); nobody was told. Nightly encrypted rose-backup copies ~/.local/state/rose-* to Nexus for recovery (Tom and maintainers hold the backup key).'}
    if action == 'list':
        if not path.is_file():
            if request.get('date') is not None:
                journal_db.valid_day(request.get('date'))
            return {'ok': True, 'entries': []}
        return {'ok': True, 'entries': journal_db.entries(path, day=request.get('date'))}
    if action == 'days':
        return {'ok': True, 'days': journal_db.days(path) if path.is_file() else []}
    if action == 'condense':
        if not path.is_file():
            raise ValueError('journal is empty; nothing to condense')
        return {'ok': True, **journal_db.condense(path, request.get('ids'), request.get('text'))}
    if action == 'archived':
        if not path.is_file():
            if request.get('date') is not None:
                journal_db.valid_day(request.get('date'))
            return {'ok': True, 'archived': []}
        return {'ok': True, 'archived': journal_db.archived(path, day=request.get('date'))}
    raise ValueError('action must be add, list, days, condense or archived')


def main() -> int:
    try:
        raw = sys.stdin.read()
        request = json.loads(raw or '{}')
        print(json.dumps(handle(request), ensure_ascii=False))
        return 0
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
