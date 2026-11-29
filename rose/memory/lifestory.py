#!/usr/bin/env python3
"""Rose's life story (backlog R07): Life so far + Yesterday, written by Rose.

Her effective description each turn is: agent.md (permanent personality)
+ "Life so far" + "Yesterday". Rose writes them herself with the
``rose_memory`` tool, one completed day at a time, from her own notes:

    {"action": "pending", "day": null, "yesterday": null, "milestone": null}
    {"action": "commit", "day": "2026-11-29", "yesterday": "...", "milestone": "..."}
    {"action": "show",    "day": null, "yesterday": null, "milestone": null}

``pending`` lists every completed day (oldest first) whose notes are not yet
consolidated, and any late notes for days already written. ``commit`` writes
one day: the previous Yesterday's ``milestone`` (Rose's choice, may be null)
joins Life so far as a dated line, ``yesterday`` becomes the new Yesterday,
and the day's notes are marked processed. Days must be committed in order;
committing a day twice changes nothing. Days follow Syra's local time zone
(Europe/Sofia).

State: ~/.local/state/rose-memory/lifestory.json (0600, atomic writes).
Life so far starts empty: a sourced first biography needs Tom's and Rose's
approval (backlog R07) and can be added with ``seed``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

STATE_DIR = Path(os.environ.get('ROSE_MEMORY_DIR',
                 Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'rose-memory'))
MAX_YESTERDAY = 2000
MAX_MILESTONE = 400
MAX_LIFE = 6000          # beyond this, Rose is asked to condense (not done automatically)


def day_of(ts):
    return time.strftime('%Y-%m-%d', time.localtime(ts))


class LifeStory:
    def __init__(self, state_dir=None, notes_db=None, clock=time.time):
        self.dir = Path(state_dir or STATE_DIR)
        self.path = self.dir / 'lifestory.json'
        self.clock = clock
        if notes_db is None:
            sys.path.insert(0, str(HERE))
            import rose_notes                      # the same notes.db the rose_note tool writes
            notes_db = rose_notes.open_db()
        self.notes = notes_db

    # -- state ------------------------------------------------------------
    def load(self):
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            data = {}
        return {'life_so_far': data.get('life_so_far', []), 'yesterday': data.get('yesterday', ''),
                'yesterday_day': data.get('yesterday_day'), 'last_day': data.get('last_day'),
                'seed': data.get('seed', '')}

    def save(self, state):
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as stream:
            json.dump(state, stream, ensure_ascii=False, indent=1)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, self.path)

    # -- notes by day -------------------------------------------------------
    def _unprocessed(self):
        with self.notes._get_connection() as conn:
            rows = conn.execute('SELECT id, ts, text FROM notes WHERE processed = 0 ORDER BY ts, rowid').fetchall()
        return [{'id': r[0], 'day': day_of(r[1]), 'time': time.strftime('%H:%M', time.localtime(r[1])),
                 'text': r[2]} for r in rows]

    def pending(self):
        state, today = self.load(), day_of(self.clock())
        days, late = {}, []
        for note in self._unprocessed():
            if note['day'] >= today:
                continue                                  # today is not complete yet
            if state['last_day'] and note['day'] <= state['last_day']:
                late.append(note)                         # written after its day was consolidated
            else:
                days.setdefault(note['day'], []).append(note)
        return {'ok': True, 'today': today, 'last_consolidated_day': state['last_day'],
                'days': [{'day': d, 'notes': [{k: n[k] for k in ('time', 'text')} for n in notes]}
                         for d, notes in sorted(days.items())],
                'late_notes': [{k: n[k] for k in ('day', 'time', 'text')} for n in late],
                'current_yesterday': state['yesterday'],
                'hint': ('Commit the oldest day first. Late notes are included in the next commit.'
                         if days or late else 'Nothing to consolidate.')}

    def commit(self, day, yesterday, milestone=None):
        if not isinstance(day, str) or len(day) != 10:
            raise ValueError('day must look like 2026-11-29')
        yesterday = (yesterday or '').strip()
        if not yesterday or len(yesterday) > MAX_YESTERDAY:
            raise ValueError(f'yesterday must be 1..{MAX_YESTERDAY} characters')
        milestone = (milestone or '').strip() or None
        if milestone and len(milestone) > MAX_MILESTONE:
            raise ValueError(f'milestone must be at most {MAX_MILESTONE} characters')
        state = self.load()
        if state['last_day'] and day <= state['last_day']:
            return {'ok': True, 'changed': False, 'note': f'{day} was already consolidated'}
        pending = self.pending()
        oldest = pending['days'][0]['day'] if pending['days'] else None
        if day >= pending['today']:
            raise ValueError('only completed days can be consolidated')
        if oldest and day != oldest:
            raise ValueError(f'commit {oldest} first: days are consolidated in order')
        if milestone:
            state['life_so_far'].append({'day': state['yesterday_day'] or day, 'text': milestone})
        state.update(yesterday=yesterday, yesterday_day=day, last_day=day)
        ids = [n['id'] for n in self._unprocessed() if n['day'] <= day]
        self.save(state)                                  # checkpoint first ...
        self.notes.mark_processed(ids)                    # ... then markers (re-runnable)
        size = sum(len(m['text']) for m in state['life_so_far'])
        return {'ok': True, 'changed': True, 'day': day, 'notes_consolidated': len(ids),
                'life_so_far_entries': len(state['life_so_far']),
                'note': ('Life so far is getting long: consider condensing it.' if size > MAX_LIFE else '')}

    def seed(self, text):
        state = self.load()
        state['seed'] = text.strip()
        self.save(state)

    # -- what the model sees -------------------------------------------------
    def describe(self):
        """The 'Life so far' and 'Yesterday' sections appended to agent.md."""
        state = self.load()
        parts = []
        life = [state['seed']] if state['seed'] else []
        life += [f"- {m['day']}: {m['text']}" for m in state['life_so_far']]
        if life:
            parts += ['## Life so far', '\n'.join(life)]
        if state['yesterday']:
            parts += [f"## Yesterday ({state['yesterday_day']})", state['yesterday']]
        return '\n\n'.join(parts)


def handle(request, story):
    action = request.get('action')
    if action == 'pending':
        return story.pending()
    if action == 'commit':
        return story.commit(request.get('day'), request.get('yesterday'), request.get('milestone'))
    if action == 'show':
        return {'ok': True, 'memory': story.describe() or '(empty: no day consolidated yet)'}
    raise ValueError('action must be pending, commit or show')


def main():
    try:
        request = json.loads(sys.stdin.read() or '{}')
        if not isinstance(request, dict):
            raise ValueError('input must be a JSON object')
        print(json.dumps(handle(request, LifeStory()), ensure_ascii=False))
        return 0
    except (ValueError, OSError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}))
        return 1


if __name__ == '__main__':
    sys.exit(main())
