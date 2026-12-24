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

Her own mind at home drafts a day for her (waking.py). A draft is not settled: ``drafts`` shows them, ``amend`` changes one (day "waking" is the
one about the last conversation), ``discard`` throws one away, and ``commit`` with yesterday null settles the draft as it stands.

State: ~/.local/state/rose-memory/lifestory.json and drafts.json (0600, atomic writes).
Life so far starts empty: a sourced first biography needs Tom's and Rose's
approval (backlog R07) and can be added with ``seed``.
"""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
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
        self._write(self.path, state)

    def _write(self, path, state):
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as stream:
            json.dump(state, stream, ensure_ascii=False, indent=1)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)

    # -- drafts ---------------------------------------------------------------
    def drafts(self):
        try:
            data = json.loads((self.dir / 'drafts.json').read_text())
        except (OSError, ValueError):
            data = {}
        return {'waking': data.get('waking'), 'days': data.get('days', {})}

    @contextmanager
    def drafting(self):
        """The chat drafts while Rose's tool may be changing a draft: one at a time."""
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        with os.fdopen(os.open(self.dir / 'drafts.lock', os.O_WRONLY | os.O_CREAT, 0o600), 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            data = self.drafts()
            yield data
            self._write(self.dir / 'drafts.json', data)

    def new_waking(self, name):
        """A new conversation has begun; the last one lies in the log as `name` and still has to be read."""
        with self.drafting() as data:
            data['waking'] = {'from': name, 'at': self.clock()}

    def draft_waking(self, text, since):
        with self.drafting() as data:
            if (data['waking'] or {}).get('from') == since:      # not when she threw it away or wrote it herself meanwhile
                data['waking'] = {'text': text, 'at': self.clock()}

    def draft_day(self, day, yesterday, milestone):
        with self.drafting() as data:
            data['days'].setdefault(day, {'yesterday': yesterday, 'milestone': milestone, 'at': self.clock(), 'dropped': not yesterday})

    def open_days(self):
        done = self.load()['last_day'] or ''
        return {day: d for day, d in sorted(self.drafts()['days'].items()) if day > done and not d.get('dropped')}

    def amend(self, day, yesterday=None, milestone=None):
        with self.drafting() as data:
            if day == 'waking':
                if not (yesterday or '').strip():
                    raise ValueError('yesterday is the new text about your last conversation')
                data['waking'] = {'text': yesterday.strip(), 'at': self.clock(), 'by_rose': True}
            else:
                if day not in self.open_days():
                    raise ValueError(f'there is no open draft for {day}')
                draft = data['days'][day]
                if yesterday is not None:
                    draft['yesterday'] = yesterday.strip()
                if milestone is not None:
                    draft['milestone'] = milestone.strip() or None
                draft['by_rose'] = True
        return self.show_drafts()

    def discard(self, day):
        with self.drafting() as data:
            if day == 'waking':
                data['waking'] = None
            elif day in self.open_days():
                data['days'][day]['dropped'] = True
            else:
                raise ValueError(f'there is no open draft for {day}')
        return self.show_drafts()

    def show_drafts(self):
        return {'ok': True, 'about_your_last_conversation': (self.drafts()['waking'] or {}).get('text'),
                'days': [{'day': day, 'yesterday': d['yesterday'], 'milestone': d['milestone']} for day, d in self.open_days().items()],
                'hint': 'Drafts are not settled. amend changes one, discard throws it away, commit with yesterday null settles it as it stands.'}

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
        draft = self.open_days().get(day)
        if yesterday is None and draft:
            yesterday = draft['yesterday']
            milestone = draft['milestone'] if milestone is None else milestone
            own_line = True                               # a drafted line is about that day itself
        else:
            own_line = False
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
        waiting = sorted({d['day'] for d in pending['days']} | set(self.open_days()))
        oldest = waiting[0] if waiting else None
        if day >= pending['today']:
            raise ValueError('only completed days can be consolidated')
        if oldest and day != oldest:
            raise ValueError(f'commit {oldest} first: days are consolidated in order')
        if milestone:
            state['life_so_far'].append({'day': day if own_line else state['yesterday_day'] or day, 'text': milestone})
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
        for day, d in self.open_days().items():
            parts += [f'## Draft for your Yesterday ({day}), not settled',
                      'Your own mind at home wrote this from the log; you have not reviewed it. With rose_memory you change it (amend), settle it (commit) or '
                      'throw it away (discard).\n' + d['yesterday'] + (f"\nProposed line for Life so far: {d['milestone']}" if d['milestone'] else '')]
        waking = self.drafts()['waking']
        if waking and waking.get('text'):
            parts += ['## Your last conversation, before Syra was powered up',
                      ('' if waking.get('by_rose') else 'A draft by your own mind at home; change it with rose_memory (amend, day "waking").\n') + waking['text']]
        elif waking:
            parts += ['## Your last conversation', 'It is kept in the log, and your mind at home has not read it yet. Say so if somebody refers to it.']
        return '\n\n'.join(parts)


def handle(request, story):
    action = request.get('action')
    if action == 'pending':
        return story.pending()
    if action == 'commit':
        return story.commit(request.get('day'), request.get('yesterday'), request.get('milestone'))
    if action == 'show':
        return {'ok': True, 'memory': story.describe() or '(empty: no day consolidated yet)'}
    if action == 'drafts':
        return story.show_drafts()
    if action == 'amend':
        return story.amend(request.get('day'), request.get('yesterday'), request.get('milestone'))
    if action == 'discard':
        return story.discard(request.get('day'))
    raise ValueError('action must be pending, drafts, amend, discard, commit or show')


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
