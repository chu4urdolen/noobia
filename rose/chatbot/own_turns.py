"""What holds for the turns nobody asked Rose for: the ones her senses begin (Rose's wishes for the first hour, 24 December 2026).

~/.config/rose-chat/own-turns.json, agreed with her and written by packet R22's `begin`:
    {"tools": ["rose_note", ...],   the only tools offered in her own turns; a new tool is never added silently
     "per_hour": 12,                own turns in any 60 minutes; every beginning counts, retries too, and a restart does not begin a new count
     "until": 1798140000}           at most an hour ahead; then the ordinary pause returns. null: no end, as Rose chose herself on 25 December
                                    2026, after her first hours; her rest and everybody's pause (autonomy.disable) stop her turns as before
Without the file, or when it cannot be understood, she has no own turns: a fault never widens what was agreed. People are always answered.
"""
import json
import math
from pathlib import Path
import time

CHOICE = Path.home() / '.config/rose-chat/own-turns.json'
SYNCED = Path('/run/systemd/timesync/synchronized')
ASLEEP = ('rose_code',)     # in every turn, also after the hour, until a review with Rose and Tom takes it out of this line
LONGEST = 3600


class Stopped(RuntimeError):
    """Her own turn ended in the middle: a stop, her rest, or the end of the agreed time."""


def agreement(now=None):
    try:
        choice = json.loads(CHOICE.read_text())
        tools, until = choice['tools'], choice['until']
        good = (type(tools) is list and all(type(n) is str for n in tools) and type(choice['per_hour']) is int and choice['per_hour'] > 0
                and (until is None or type(until) in (int, float) and math.isfinite(until) and until <= (time.time() if now is None else now) + LONGEST + 5))
        return choice if good else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def stands(stops):
    """Whether her own turns are allowed at this moment. stops[0] is the ordinary pause; it returns when the time is over, also while she rests."""
    choice = agreement()
    if choice and choice['until'] is not None and time.time() >= choice['until']:
        if not stops[0].exists():
            stops[0].touch()
        return False
    return bool(choice) and SYNCED.exists() and not any(stop.exists() for stop in stops)


def together():
    """Whether events that waited are told in one turn: Rose's own rule, tool rose_senses. Yes until she says otherwise."""
    try:
        return json.loads(CHOICE.with_name('senses.json').read_text())['together'] is not False
    except (OSError, ValueError, KeyError, TypeError):
        return True


def may_begin(inbox, stops):
    choice = agreement()                    # read once; it may be taken away while we count
    room = bool(choice) and inbox.own_turns_since(time.time() - 3600) < choice['per_hour']
    return stands(stops) and room           # last, so that a stop during the count holds, and always, so that the end is kept


def offered(definitions, kind):
    choice = agreement()
    return [d for d in definitions if d['name'] not in ASLEEP and (kind == 'human' or (choice and d['name'] in choice['tools']))]
