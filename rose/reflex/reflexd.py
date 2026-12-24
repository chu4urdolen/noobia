#!/usr/bin/env python3
"""rose-reflexd: fire Rose's reflexes on sense lines, with no model involved (R08).

Follows the journal (identifier noobia-sense) from a saved cursor. For each
line and each enabled reflex whose pattern matches it, runs the reflex's
script once (event id = the journal cursor, so a restart never repeats a run),
then reports the outcome as a sense line marked cause=reflex:
``reflex fired`` (P0, quiet) or ``reflex failed`` (P1, reaches Rose).

Guards: nothing marked cause=reflex triggers a reflex; at most RATE runs per
reflex per minute; scripts run for at most 5 s with a clean environment.
Stops (lines are read and dropped, never replayed later) while
~/.config/rose-chat/autonomy.disable or ~/.config/rose-chat/reflex.disable
exists. Never reboots or powers off anything (Principle 10).

    rose-reflexd            # run until SIGTERM
    rose-reflexd --once     # one pass (tests, checks)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from rose_reflex import Reflexes, run_script  # noqa: E402  (also puts common/autonomy on sys.path)
import sense  # noqa: E402

VIEW = 'noobia-sense'
RATE = 6
COOLDOWN_S = 2.0
STOPS = [Path.home() / '.config/rose-chat/autonomy.disable', Path.home() / '.config/rose-chat/autonomy.rest',
         Path.home() / '.config/rose-chat/reflex.disable']


def _matches(pattern, line):
    try:
        return re.search(pattern, line) is not None
    except re.error:
        return False  # one bad rule must not stop the others


class Journal:
    """Minimal journald follower that keeps each entry's cursor."""

    def __init__(self, state_file, run=subprocess.run):
        self.state_file, self.run = Path(state_file), run
        self.failures = 0
        try:
            self.cursor = json.loads(self.state_file.read_text()).get('cursor')
        except (OSError, ValueError):
            self.cursor = None
        if not self.cursor:
            self.cursor = self._tail()
            self.save()

    def _tail(self):
        done = self.run(['journalctl', '-t', VIEW, '-n', '1', '-o', 'json', '--no-pager'],
                        capture_output=True, text=True, timeout=5)
        lines = [l for l in done.stdout.splitlines() if l.strip()]
        if lines:
            return json.loads(lines[-1]).get('__CURSOR')
        done = self.run(['journalctl', '-n', '0', '--show-cursor', '--no-pager'],
                        capture_output=True, text=True, timeout=5)
        for line in done.stdout.splitlines():
            if line.startswith('-- cursor:'):
                return line.split(None, 2)[2].strip()
        return None

    def read(self):
        cmd = ['journalctl', '-t', VIEW, '-o', 'json', '--no-pager']
        cmd += ['--after-cursor', self.cursor] if self.cursor else ['-n', '0']
        done = self.run(cmd, capture_output=True, text=True, timeout=10)
        if done.returncode != 0:
            self.failures += 1
            if self.failures >= 3:                      # same rule as common/autonomy/views.py
                self.failures, self.cursor = 0, self._tail()
                self.save()
                sys.stderr.write('reflexd: cursor re-anchored at the journal end\n')
            return []
        self.failures = 0
        entries = []
        for raw in done.stdout.splitlines():
            try:
                entry = json.loads(raw)
            except ValueError:
                continue
            if entry.get('__CURSOR') and entry.get('MESSAGE'):
                entries.append((entry['__CURSOR'], str(entry['MESSAGE']).strip()))
        return entries

    def advance(self, cursor):
        self.cursor = cursor

    def save(self):
        self.state_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix('.tmp')
        tmp.write_text(json.dumps({'cursor': self.cursor}))
        os.replace(tmp, self.state_file)


class Runner:
    def __init__(self, reflexes, journal, emit=sense.emit, clock=time.time, stops=STOPS, cooldown_s=COOLDOWN_S):
        self.reflexes, self.journal, self.emit, self.clock, self.stops = reflexes, journal, emit, clock, stops
        self.cooldown_s = cooldown_s
        self.limited = {}
        self.last_fired = {}

    def stopped(self):
        return any(p.exists() for p in self.stops)

    def rules(self):
        with self.reflexes.engine._get_connection() as conn:
            return conn.execute('''SELECT r.id, r.pattern, r.script_path, n.name, n.version FROM reflexes r
                                   JOIN rose_names n ON n.rule_id = r.id
                                   WHERE r.enabled = 1 AND n.removed = 0''').fetchall()

    def recent_runs(self, rule_id):
        with self.reflexes.engine._get_connection() as conn:
            (count,) = conn.execute('SELECT COUNT(*) FROM reflex_executions WHERE reflex_id = ? AND executed_at > ?',
                                    (rule_id, self.clock() - 60)).fetchone()
        return count

    def claim(self, rule_id, event_id):
        """Record the run before it happens: a crash never causes a second run."""
        try:
            with self.reflexes.engine._get_connection() as conn:
                conn.execute('INSERT INTO reflex_executions (reflex_id, event_id, executed_at) VALUES (?, ?, ?)',
                             (rule_id, event_id, self.clock()))
            return True
        except sqlite3.IntegrityError:
            return False

    def step(self):
        entries = self.journal.read()
        fired = []
        if entries and not self.stopped():
            rules = self.rules()
            for cursor, line in entries:
                if 'cause=reflex' not in line:
                    event_id = hashlib.sha256(cursor.encode()).hexdigest()[:24]
                    for rule_id, pattern, script, name, version in rules:
                        if _matches(pattern, line):
                            fired += self.fire(rule_id, script, name, version, event_id, line)
                self.journal.advance(cursor)
        elif entries:
            self.journal.advance(entries[-1][0])        # stopped: drop, never replay
        if entries:
            self.journal.save()
        return fired

    def fire(self, rule_id, script, name, version, event_id, line):
        now = self.clock()
        if 0 <= now - self.last_fired.get(rule_id, -1e9) < self.cooldown_s:
            return []
        if self.recent_runs(rule_id) >= RATE:
            if self.limited.get(rule_id, 0) < now - 60:
                self.limited[rule_id] = now
                self.emit(1, 'reflex', 'rate_limited', fields={'name': name, 'cause': 'reflex'},
                          text=f'reflex {name} fired {RATE} times in a minute and is held back')
            return []
        if not self.claim(rule_id, event_id):
            return []
        self.last_fired[rule_id] = now
        done = run_script(script, event_id, line)
        with self.reflexes.engine._get_connection() as conn:
            conn.execute('UPDATE reflex_executions SET exit_code = ?, output = ? WHERE reflex_id = ? AND event_id = ?',
                         (done['exit_code'], done['output'], rule_id, event_id))
        fields = {'name': name, 'version': version, 'exit': done['exit_code'], 'cause': 'reflex'}
        if done['exit_code'] == 0:
            self.emit(0, 'reflex', 'fired', fields=fields)
        else:
            self.emit(1, 'reflex', 'failed', fields=fields, text=done['output'][:200] or 'no output')
        return [{'name': name, 'version': version, 'event': event_id, **done}]


def main(argv=None):
    parser = argparse.ArgumentParser(description='Fire Rose\'s reflexes on sense lines.')
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args(argv)
    reflexes = Reflexes()
    runner = Runner(reflexes, Journal(reflexes.state / 'reflexd-cursor.json'))
    if args.once:
        print(json.dumps(runner.step()))
        return 0
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    while not stop:
        try:
            runner.step()
        except (OSError, subprocess.SubprocessError, sqlite3.Error) as exc:
            sys.stderr.write(f'reflexd: {type(exc).__name__}: {exc}\n')
            time.sleep(5)
        time.sleep(1)
    return 0


if __name__ == '__main__':
    sys.exit(main())
