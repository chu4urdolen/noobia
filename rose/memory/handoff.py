#!/usr/bin/env python3
"""Rose's handoff: what one waking leaves for the next, and what the clock says (Argus, Council #6: "the first thing her autonomy writes is
a handoff, a state note the next waking reads before it acts").

As the tool rose_handoff it reads one JSON object and prints JSON:

    {"action": "write", "text": "I promised Tom a song; the camera is unplugged"}
    {"action": "show", "text": null}
    {"action": "earlier", "text": null}      # the notes before this one

The chat calls `heading(first)` for every turn and `turn_done()` after it. The chat keeps the recent conversation over a restart; the first turn
after a start is still a waking: it gets the time she was last awake and her note, whole. Every other turn gets the time only.
State: ~/.local/state/rose-memory/handoff.json (notes, all kept) and last-turn (a time stamp), 0600.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import sys
import time

STATE = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'rose-memory'
SYNCED = Path('/run/systemd/timesync/synchronized')


def write(path, text):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.new')
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary, path)


@contextmanager
def alone():
    """One writer at a time: reading, adding and replacing belong together."""
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with os.fdopen(os.open(STATE / 'handoff.lock', os.O_WRONLY | os.O_CREAT, 0o600), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def notes():
    try:
        return json.loads((STATE / 'handoff.json').read_text())
    except FileNotFoundError:
        return []


def when(stamp):
    return time.strftime('%A %d %B %Y, %H:%M', time.localtime(stamp))


def ago(seconds):
    if seconds < 0:
        return 'in the future by this clock, so one of the two times is wrong'
    minutes = int(seconds // 60)
    if minutes < 60:
        return f'{minutes} min ago'
    return f'{minutes // 60} h {minutes % 60} min ago' if minutes < 2880 else f'{minutes // 1440} days ago'


SHOWN = []       # Forge messages in the turn that is running; told once it is done


def forge():
    folder = str(Path(__file__).resolve().parent.parent / 'forge_talk')
    if folder not in sys.path:
        sys.path.append(folder)
    import forge_inbox
    return forge_inbox


def from_the_others():
    """What other Noobs have said to her since the last turn (rose/forge_talk/forge_inbox.py), or ''."""
    SHOWN.clear()
    try:
        text, shown = forge().arrived()
        SHOWN.extend(shown)
        return text
    except ImportError:
        return ''
    except Exception:
        return 'Messages from other Noobs could not be read. That is a fault; it does not mean nobody wrote.'


def heading(first, now=None, remembered=False):
    now = time.time() if now is None else now
    lines = [f'Now: {when(now)}' + ('.' if SYNCED.exists() else
             ', by a clock that has not been checked against the network since this start. Do not rely on it.')]
    if first:
        try:
            last = float((STATE / 'last-turn').read_text())
            before = 'the recent conversation is still in front of you, and anything older is not' if remembered else 'what was said before is not in front of you'
            lines.append(f'You have just woken: {before}. Your last turn was {when(last)}, {ago(now - last)}.')
        except (OSError, ValueError):
            lines.append('You have just woken, and there is no record of an earlier turn.')
        try:
            kept = notes()
            lines.append(f'Your handoff note to yourself, written {when(kept[-1]["at"])}: {kept[-1]["text"]}' if kept else
                         'There is no handoff note from an earlier waking.')
        except (OSError, ValueError, LookupError, TypeError):
            lines.append('Your handoff note could not be read. That is a fault, not an empty note.')
    return '\n'.join(lines + [text for text in [from_the_others()] if text])


def turn_done():
    if SHOWN:
        forge().told(SHOWN)
        SHOWN.clear()
    write(STATE / 'last-turn', repr(time.time()))


def handle(request):
    action, text = request.get('action'), request.get('text')
    if action == 'write':
        if not isinstance(text, str) or not text.strip():
            raise ValueError('text is what you want your next waking to know')
        with alone():
            kept = notes() + [{'at': time.time(), 'text': text}]
            write(STATE / 'handoff.json', json.dumps(kept, ensure_ascii=False, indent=1))
        return {'ok': True, 'written': when(kept[-1]['at']), 'note': 'Your next waking reads this first. Earlier notes are kept.'}
    kept = notes()
    chosen = kept[-1:] if action == 'show' else kept[:-1] if action == 'earlier' else None
    if chosen is None:
        raise ValueError('action is write, show or earlier')
    return {'ok': True, 'notes': [{'written': when(n['at']), 'text': n['text']} for n in chosen]}


if __name__ == '__main__':
    try:
        print(json.dumps(handle(json.loads(sys.stdin.read() or '{}')), ensure_ascii=False))
    except (ValueError, OSError, LookupError, TypeError, AttributeError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}))
        sys.exit(1)
