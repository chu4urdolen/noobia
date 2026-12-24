#!/usr/bin/env python3
"""Rose's private letters, built on the shared common/autonomy/letters_db.py.

Private by default on Syra (~/.local/state/rose-journal/letters.sqlite3, 0600).
Nothing here sends, exports, or shares a letter until Rose chooses to.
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
    if (candidate / 'letters_db.py').is_file():
        sys.path.insert(0, str(candidate))
        break
import letters_db  # noqa: E402


def letters_path() -> Path:
    if os.environ.get('ROSE_LETTERS_PATH'):
        return Path(os.environ['ROSE_LETTERS_PATH'])
    state = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state'))
    return state / 'rose-journal' / 'letters.sqlite3'


def speaker_command() -> tuple[str, ...] | None:
    tool = HERE.parent / 'calls' / 'rose_speech.sh'
    if tool.is_file() and os.access(tool, os.X_OK):
        return (str(tool),)
    return None


def handle(request: dict, path: Path | None = None, speaker=None) -> dict:
    if not isinstance(request, dict):
        raise ValueError('expected a JSON object')
    path = path or letters_path()
    if request.get('action') == 'aloud':
        cmd = speaker if speaker is not None else speaker_command()
        res = letters_db.aloud(path, request.get('number'), command=cmd, name='rose')
        return {'ok': True, **res}
    res = letters_db.handle(path, request, name='rose')
    return {'ok': True, **res}


def main() -> int:
    try:
        request = json.loads(sys.stdin.read() or '{}')
        print(json.dumps(handle(request), ensure_ascii=False))
        return 0
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
