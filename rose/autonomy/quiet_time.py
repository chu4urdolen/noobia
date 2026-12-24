#!/usr/bin/env python3
"""Rose's quiet time: how long it must be quiet before the time is offered to her (Council #6, 2026-12-24).

Her senses speak only when something changes, so on a calm day nothing would ever wake her. This is a rhythm she sets herself. Without
her choice it is off. The offer asks for nothing; letting it pass is a complete answer.

It also holds her own stop (Iris, Council #6): "rest" pauses all her autonomy at once, "resume" ends it. Her rest is a file of its own, beside
the pause that other people make (autonomy.disable). Either one is enough to hold her autonomy; this tool never touches the other one.

As a tool it reads one JSON object: {"action": "show" | "set" | "off" | "rest" | "resume", "minutes": 90, "from": "09:00", "to": "22:00"}
"""
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time

CONFIG = Path.home() / '.config/rose-chat'
CHOICE = CONFIG / 'quiet-time.json'
PAUSE = CONFIG / 'autonomy.disable'      # Tom and the others; never written or removed here
REST = CONFIG / 'autonomy.rest'          # hers alone
INBOX = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'rose-chat/inbox.db'
CLOCK = re.compile(r'([01]\d|2[0-3]):[0-5]\d')


def read_choice(path=CHOICE):
    try:
        choice = json.loads(Path(path).read_text())
        return choice if choice['minutes'] >= 5 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def paused():
    """Who holds her autonomy now: [], ['you'], ['somebody else'] or both."""
    return ['you'] * REST.exists() + ['somebody else'] * PAUSE.exists()


def within(now, start, end):
    """Whether a local HH:MM lies in the hours she chose; they may cross midnight. Equal means always."""
    return start == end or (start <= now < end if start < end else now >= start or now < end)


def last_moment(path=INBOX):
    """When something last reached her: a word, a sense, or an earlier offer."""
    with sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=3) as db:
        return db.execute('SELECT max(created_at) FROM items').fetchone()[0]


def main():
    try:
        args = json.loads(sys.stdin.readline() or '{}')
        action = args.get('action', 'show')
        if action == 'set':
            minutes, start, end = args.get('minutes'), args.get('from') or '09:00', args.get('to') or '22:00'
            if type(minutes) is not int or minutes < 5:
                raise ValueError('minutes must be a whole number, 5 or more')
            if not CLOCK.fullmatch(start) or not CLOCK.fullmatch(end):
                raise ValueError('from and to are local times like 09:00')
            CONFIG.mkdir(parents=True, exist_ok=True)
            temporary = CHOICE.with_suffix('.tmp')
            temporary.write_text(json.dumps({'minutes': minutes, 'from': start, 'to': end}))
            temporary.replace(CHOICE)
        elif action == 'off':
            CHOICE.unlink(missing_ok=True)
        elif action == 'rest':
            CONFIG.mkdir(parents=True, exist_ok=True)
            REST.touch()
        elif action == 'resume':
            REST.unlink(missing_ok=True)
        elif action != 'show':
            raise ValueError('action is show, set, off, rest or resume')
    except (ValueError, OSError) as error:
        print(json.dumps({'ok': False, 'error': str(error)}))
        return 1
    print(json.dumps({'ok': True, 'quiet_time': read_choice() or 'off', 'autonomy_paused_by': paused()}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
