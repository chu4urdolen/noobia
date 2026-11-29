#!/usr/bin/env python3
"""Rose's personal notes (backlog R07, first step): she chooses what to remember.

Reads one JSON object on stdin (the rose_note tool) and prints JSON:

    {"action": "remember", "text": "Tom showed me the fog machine", "query": null, "limit": null}
    {"action": "search", "text": null, "query": "fog machine", "limit": 5}
    {"action": "recent", "text": null, "query": null, "limit": 5}

Storage: the shared NotesDB (common/autonomy/memory/notes.py, SQLite + FTS5)
in ~/.local/state/rose-memory/notes.db, mode 0600. Original text is kept
as written; search is word-based (meaning search is a later step).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
import time

NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))
from common.autonomy.memory.notes import NotesDB  # noqa: E402

DB = Path(os.environ.get('ROSE_NOTES_DB',
                         Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state'))
                         / 'rose-memory/notes.db'))
MAX_TEXT = 2000


def open_db():
    previous = os.umask(0o077)          # private files, without changing the caller's umask
    try:
        DB.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        db = NotesDB(DB)
        os.chmod(DB, 0o600)
    finally:
        os.umask(previous)
    return db


def fts_query(query):
    """Plain words -> a safe FTS5 query (any word matches); None if no words."""
    words = re.findall(r'\w+', query or '')[:12]
    return ' OR '.join('"' + w + '"' for w in words) or None


def shown(note):
    return {'id': note.id, 'date': time.strftime('%Y-%m-%d %H:%M', time.localtime(note.ts)),
            'text': note.text}


def handle(request, db):
    action = request.get('action')
    limit = request.get('limit') or 5
    if not isinstance(limit, int) or not 1 <= limit <= 20:
        raise ValueError('limit must be 1..20')
    if action == 'remember':
        text = (request.get('text') or '').strip()
        if not text or len(text) > MAX_TEXT:
            raise ValueError(f'text must be 1..{MAX_TEXT} characters')
        return {'ok': True, 'remembered': db.add_note(text, tags='rose')}
    if action == 'search':
        query = fts_query(request.get('query'))
        if not query:
            raise ValueError('query must contain at least one word')
        return {'ok': True, 'notes': [shown(n) for n in db.search(query, limit)]}
    if action == 'recent':
        with db._get_connection() as conn:
            rows = conn.execute('SELECT id, ts, text FROM notes ORDER BY ts DESC, rowid DESC LIMIT ?',
                                (limit,)).fetchall()
        return {'ok': True, 'notes': [{'id': r[0], 'date': time.strftime('%Y-%m-%d %H:%M', time.localtime(r[1])),
                                       'text': r[2]} for r in rows]}
    raise ValueError('action must be remember, search or recent')


def main():
    try:
        request = json.loads(sys.stdin.read() or '{}')
        if not isinstance(request, dict):
            raise ValueError('input must be a JSON object')
        print(json.dumps(handle(request, open_db())))
        return 0
    except (ValueError, OSError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}))
        return 1


if __name__ == '__main__':
    sys.exit(main())
