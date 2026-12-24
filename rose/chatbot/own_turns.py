"""What holds for the turns nobody asked Rose for: the ones her senses begin (Rose's wishes for the first hour, 24 December 2026).

~/.config/rose-chat/own-turns.json, agreed with her:
    {"tools": ["rose_note", ...],   the only tools offered in her own turns; a new tool is never added silently
     "asleep": ["rose_code"],       offered to nobody while this agreement runs, also not when Tom talks with her
     "per_hour": 12,                own turns in any 60 minutes, counted in her inbox, so a restart does not begin a new count
     "until": 1798140000}           then she is paused as usual, for the review with her and Tom; null: no end was agreed
Without the file, or when it cannot be understood, she has no own turns: a fault never widens what was agreed. People are always answered.
"""
import json
from pathlib import Path
import time

CHOICE = Path.home() / '.config/rose-chat/own-turns.json'
SYNCED = Path('/run/systemd/timesync/synchronized')


def agreement():
    try:
        choice = json.loads(CHOICE.read_text())
        until = choice['until']
        good = (type(choice['per_hour']) is int and choice['per_hour'] > 0 and (until is None or type(until) in (int, float))
                and all(isinstance(n, str) for n in choice['tools'] + choice['asleep']))
        return choice if good else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def over(choice, now=None):
    return bool(choice) and choice['until'] is not None and (time.time() if now is None else now) >= choice['until']


def may_begin(inbox, stop):
    """Whether something she sensed may wake her now. When the agreed time is over, the ordinary pause is put in place."""
    choice = agreement()
    if not choice:
        return False
    if choice['until'] is not None and not SYNCED.exists():
        return False                    # a clock nobody checked cannot say whether the hour is over
    if over(choice):
        stop.touch()
        return False
    return inbox.own_turns_since(time.time() - 3600) < choice['per_hour']


def offered(definitions, kind):
    choice = agreement()
    if kind != 'human':
        return [d for d in definitions if choice and d['name'] in choice['tools'] and d['name'] not in choice['asleep']]
    asleep = choice['asleep'] if choice and not over(choice) else []
    return [d for d in definitions if d['name'] not in asleep]
