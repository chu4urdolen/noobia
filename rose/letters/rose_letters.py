#!/usr/bin/env python3
"""Rose's private letters, built on the shared common/autonomy/letters_db.py.

Private by default on Syra (~/.local/state/rose-journal/letters.sqlite3, 0600).
Nothing here sends, exports, or shares a letter until Rose chooses to.
"""
from __future__ import annotations

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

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


def aloud(path: Path, number, command=None, startup_wait: float = 1.5) -> dict:
    """Speak the kept words through Rose's voice without timing out on long letters.

    Starts rose_speech.sh detached with a temporary file for output (never a pipe that would SIGPIPE),
    waits briefly to catch immediate startup failures, and returns once speaking has begun.
    """
    with closing(letters_db.connect(path)) as db:
        row = letters_db._get(db, number)
    cmd = command if command is not None else speaker_command()
    if not cmd:
        raise ValueError('no speaking voice was found on this machine; read shows you the words')
    payload = json.dumps({'text': row['text']}, ensure_ascii=False).encode()
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as inp:
        inp.write(payload)
        inp.flush()
        inp.seek(0)
        proc = subprocess.Popen(list(cmd), stdin=inp, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            proc.wait(timeout=startup_wait)
        except subprocess.TimeoutExpired:
            return {'ok': True, 'number': number, 'title': row['title'],
                    'spoken_characters': len(row['text']), 'voice': 'speaking'}
        out.seek(0)
        text = out.read(4096).decode('utf-8', 'replace').strip()
    reply = (text.splitlines() or [''])[-1]
    try:
        answer = json.loads(reply)
    except ValueError:
        answer = {}
    if proc.returncode or (isinstance(answer, dict) and answer.get('ok') is False):
        why = answer.get('error') if isinstance(answer, dict) else ''
        raise ValueError('it was not spoken: ' + str(why or text or 'the voice failed')[:300])
    return {'ok': True, 'number': number, 'title': row['title'],
            'spoken_characters': len(row['text']), 'voice': answer.get('speaking') or 'spoken'}


def handle(request: dict, path: Path | None = None, speaker=None, startup_wait: float = 1.5) -> dict:
    if not isinstance(request, dict):
        raise ValueError('expected a JSON object')
    path = path or letters_path()
    if request.get('action') == 'aloud':
        return aloud(path, request.get('number'), command=speaker, startup_wait=startup_wait)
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
