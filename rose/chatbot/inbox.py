"""Rose's durable inbox: every input is committed before it is processed (R02).

One SQLite file holds every item that should reach Rose's single agent:
human messages (keyboard, microphone batches, other Noobs) and, later,
sensory observations, tool results and diagnostics. An item is

    captured  -> delivered -> acked          (normal turn)
                           -> captured       (failed, will retry)
                           -> failed         (gave up after max_attempts)
    captured/delivered -> discarded           (explicit operator cancel)

Items left ``delivered`` by a crash are delivered again on the next start,
flagged ``redelivered`` so the agent can check before repeating a physical
action. Nothing is dropped silently: a full inbox raises ``InboxFull``.

Why not ``common/autonomy/events.EventStore``: it has no attempt count or
input kind, a crashing item would be retried forever, and Syra does not
carry ``common/autonomy`` yet. States and ID style follow it so the two can
merge later.
"""
from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import threading
import time

KINDS = ('human', 'sense', 'tool', 'diagnostic')
OPEN_STATES = ('captured', 'delivered')
DEFAULT_PATH = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'rose-chat/inbox.db'


class InboxFull(ValueError):
    """Raised instead of dropping an item when the open backlog is at capacity."""


class Item:
    __slots__ = ('row', 'item_id', 'created_at', 'kind', 'source', 'text', 'priority',
                 'state', 'attempts', 'redelivered')

    def __init__(self, row, created_at, kind, source, text, priority, state, attempts):
        self.row = row
        self.item_id = f'rose-{row:010d}'
        self.created_at = created_at
        self.kind = kind
        self.source = source
        self.text = text
        self.priority = priority
        self.state = state
        self.attempts = attempts
        self.redelivered = False

    def __repr__(self):
        return f'Item({self.item_id}, {self.kind}/{self.source}, {self.state}, attempts={self.attempts})'


class Inbox:
    def __init__(self, path=DEFAULT_PATH, *, max_open=500, human_reserve=50, max_attempts=3,
                 retain_days=7.0, clock=time.time, recover=True):
        """``recover=True`` only in the one agent process: it re-opens items a crash
        left in flight. Other processes (adapters) open with ``recover=False`` and
        only ``put``."""
        self.path = Path(path)
        self.max_open = max_open
        self.human_reserve = human_reserve   # extra room only human input may use
        self.max_attempts = max_attempts
        self.retain_days = retain_days
        self.clock = clock
        self.lock = threading.Lock()
        self.wakeup = threading.Event()
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
        os.chmod(self.path, 0o600)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('''CREATE TABLE IF NOT EXISTS items (
            row INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at REAL NOT NULL,
            kind TEXT NOT NULL,
            source TEXT NOT NULL,
            text TEXT NOT NULL,
            priority INTEGER NOT NULL DEFAULT 5,
            state TEXT NOT NULL DEFAULT 'captured',
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT,
            delivered_at REAL,
            closed_at REAL)''')
        self.db.execute('CREATE INDEX IF NOT EXISTS items_state ON items (state, row)')
        self.db.execute('CREATE TABLE IF NOT EXISTS own_turns (at REAL NOT NULL)')      # one row for every time a sense woke her
        # Items a crash left in flight are open work: they are delivered again,
        # flagged, rather than lost or silently treated as done.
        self.interrupted = set()
        if recover:
            self.interrupted = {r for (r,) in self.db.execute(
                "SELECT row FROM items WHERE state = 'delivered'")}
            self.db.execute("UPDATE items SET state = 'captured' WHERE state = 'delivered'")
            self.prune()

    # -- writing ---------------------------------------------------------
    def put(self, text, source, kind='human', priority=5):
        if kind not in KINDS:
            raise ValueError('Unknown input kind')
        if not isinstance(text, str) or not text.strip():
            raise ValueError('Input must not be empty')
        if kind != 'human' and len(text) > 8000:        # what a person says is never refused for its length
            raise ValueError('An observation has 1–8000 characters')
        if not isinstance(source, str) or not source or len(source) > 40:
            raise ValueError('Source name must be 1–40 characters')
        with self.lock:
            self.db.execute('BEGIN IMMEDIATE')
            try:
                (open_count,) = self.db.execute(
                    "SELECT COUNT(*) FROM items WHERE state IN ('captured', 'delivered')").fetchone()
                limit = self.max_open + (self.human_reserve if kind == 'human' else 0)
                if open_count >= limit:
                    raise InboxFull(f'Inbox full: {open_count} open items; nothing was dropped')
                row = self.db.execute(
                    'INSERT INTO items (created_at, kind, source, text, priority) VALUES (?, ?, ?, ?, ?)',
                    (self.clock(), kind, source, text, int(priority))).lastrowid
                self.db.execute('COMMIT')
            except BaseException:
                self.db.execute('ROLLBACK')
                raise
        self.wakeup.set()
        return f'rose-{row:010d}'

    # -- the single agent worker ----------------------------------------
    def next(self, kinds=KINDS, not_before=None):
        """Claim the oldest open item of the given kinds, or None.

        ``not_before`` maps row -> earliest retry time, kept by the caller.
        """
        marks = ','.join('?' * len(kinds))
        with self.lock:
            rows = self.db.execute(
                f"SELECT row, created_at, kind, source, text, priority, state, attempts FROM items "
                f"WHERE state = 'captured' AND kind IN ({marks}) ORDER BY row",
                tuple(kinds)).fetchall()
            now = self.clock()
            for record in rows:
                if not_before and not_before.get(record[0], 0) > now:
                    continue
                item = Item(*record)
                item.redelivered = record[0] in self.interrupted
                self.interrupted.discard(record[0])
                self.db.execute('BEGIN IMMEDIATE')
                try:
                    self.db.execute(
                        "UPDATE items SET state = 'delivered', attempts = attempts + 1, delivered_at = ? WHERE row = ?",
                        (now, item.row))
                    if item.kind != 'human':
                        self.db.execute('INSERT INTO own_turns VALUES (?)', (now,))
                    self.db.execute('COMMIT')
                except BaseException:
                    self.db.execute('ROLLBACK')
                    raise
                item.state = 'delivered'
                item.attempts += 1
                return item
        return None

    def gather(self, item, room=8000):
        """Put what else came meanwhile into this claimed item, so that it is told once and together. All or nothing.

        A person's words are joined with the same person's words, without a limit (Tom, 24 December 2026: what she hears while she is busy
        accumulates until she has a slot). An item that was already begun once stays alone: it carries its own warning about repeating."""
        human = item.kind == 'human'
        with self.lock:
            text, told = item.text, []
            for row, created, source, more in self.db.execute(
                    "SELECT row, created_at, source, text FROM items WHERE state = 'captured' AND " +
                    ("kind = 'human' AND attempts = 0 AND source = ? ORDER BY row" if human else "kind != 'human' ORDER BY row"),
                    (item.source,) if human else ()).fetchall():
                if human and row in self.interrupted:
                    continue
                added = f"\n{more}" if human else f"\n\nAlso, {time.strftime('%H:%M', time.localtime(created))}, from {source}:\n{more}"
                if not human and len(text) + len(added) > room:
                    break
                text += added
                told.append(row)
            if not told:
                return 0
            self.db.execute('BEGIN IMMEDIATE')
            try:
                self.db.execute('UPDATE items SET text = ? WHERE row = ?', (text, item.row))
                self.db.executemany("UPDATE items SET state = 'discarded', last_error = ?, closed_at = ? WHERE row = ? AND state = 'captured'",
                                    [(f'told together with {item.item_id}', self.clock(), row) for row in told])
                self.db.execute('COMMIT')
            except BaseException:
                self.db.execute('ROLLBACK')
                raise
            item.text = text
        return len(told)

    def own_turns_since(self, moment):
        with self.lock:
            return self.db.execute('SELECT COUNT(*) FROM own_turns WHERE at > ?', (moment,)).fetchone()[0]

    def ack(self, item):
        self._close(item, 'acked', None, from_states=('delivered',))

    def fail(self, item, error):
        """Return the item for another try, or mark it failed after max_attempts."""
        if item.attempts >= self.max_attempts:
            self._close(item, 'failed', error, from_states=('delivered',))
            return False
        with self.lock:
            self.db.execute("UPDATE items SET state = 'captured', last_error = ? WHERE row = ? AND state = 'delivered'",
                            (str(error)[:500], item.row))
        return True

    def release(self, item, reason):
        """Put a claimed item back untouched, not counted as an attempt: nothing was
        tried (no inference backend answered). Rose waits instead of giving up."""
        with self.lock:
            cursor = self.db.execute(
                "UPDATE items SET state = 'captured', attempts = MAX(attempts - 1, 0), last_error = ? "
                "WHERE row = ? AND state = 'delivered'", (str(reason)[:500], item.row))
        if cursor.rowcount:
            item.state = 'captured'
            item.attempts = max(item.attempts - 1, 0)
        return bool(cursor.rowcount)

    def discard(self, item, reason):
        self._close(item, 'discarded', reason, from_states=OPEN_STATES)

    def discard_open(self, reason, kinds=KINDS):
        """Explicit, recorded operator discard of every open item of these kinds."""
        marks = ','.join('?' * len(kinds))
        with self.lock:
            cursor = self.db.execute(
                f"UPDATE items SET state = 'discarded', last_error = ?, closed_at = ? "
                f"WHERE state IN ('captured', 'delivered') AND kind IN ({marks})",
                (str(reason)[:500], self.clock(), *kinds))
        return cursor.rowcount

    def _close(self, item, state, error, from_states):
        """Close an item only from the expected states: a turn that finishes after an
        operator discard must not turn 'discarded' back into 'acked'."""
        marks = ','.join('?' * len(from_states))
        with self.lock:
            cursor = self.db.execute(
                f'UPDATE items SET state = ?, last_error = ?, closed_at = ? WHERE row = ? AND state IN ({marks})',
                (state, None if error is None else str(error)[:500], self.clock(), item.row, *from_states))
        if cursor.rowcount:
            item.state = state
        return bool(cursor.rowcount)

    # -- inspection and retention ---------------------------------------
    def counts(self):
        with self.lock:
            return dict(self.db.execute('SELECT state, COUNT(*) FROM items GROUP BY state').fetchall())

    def open_count(self, kinds=KINDS):
        marks = ','.join('?' * len(kinds))
        with self.lock:
            (count,) = self.db.execute(
                f"SELECT COUNT(*) FROM items WHERE state IN ('captured', 'delivered') AND kind IN ({marks})",
                tuple(kinds)).fetchone()
        return count

    def prune(self):
        """Delete closed items older than retain_days. Open items are never pruned."""
        cutoff = self.clock() - self.retain_days * 86400
        with self.lock:
            self.db.execute('DELETE FROM own_turns WHERE at < ?', (cutoff,))
            return self.db.execute(
                "DELETE FROM items WHERE state IN ('acked', 'failed', 'discarded') AND closed_at < ?",
                (cutoff,)).rowcount

    def close(self):
        with self.lock:
            self.db.close()
