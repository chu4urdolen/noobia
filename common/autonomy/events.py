"""Durable SQLite Event Store for Autonomous Noobs (Section 3.1 & NA-10).

Provides:
- SQLite WAL mode durable event persistence.
- Unique event IDs: <noob>-<boot>-<seq>.
- States: captured, ignored, unresolved, delivered, acked.
- Capacity monitoring & cleanup safeguards.
- Contract adherence: Zero event loss across restarts or busy GPU queues.
"""

from __future__ import annotations

import os
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from .noob import current_name
except ImportError:  # standalone install
    from noob import current_name


@dataclass
class EventRecord:
    event_id: str
    timestamp: float
    raw_text: str
    state: str  # captured, ignored, unresolved, delivered, acked, gave_up
    origin: str  # host or sense name
    priority: int = 0
    reason: Optional[str] = None
    batch_id: Optional[str] = None


class EventStore:
    def __init__(self, db_path: str | Path, noob_name: str | None = None, boot_id: Optional[str] = None):
        self.db_path = Path(db_path)
        self.noob_name = noob_name or current_name()
        self.boot_id = boot_id or hex(int(time.time()))[2:]
        self._seq = 0
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._get_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS events (
                    event_id TEXT PRIMARY KEY,
                    timestamp REAL NOT NULL,
                    raw_text TEXT NOT NULL,
                    state TEXT NOT NULL,
                    origin TEXT NOT NULL,
                    priority INTEGER DEFAULT 0,
                    reason TEXT,
                    batch_id TEXT,
                    attempts INTEGER DEFAULT 0,
                    created_at REAL NOT NULL
                );
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_state ON events (state);")
            # events.db may predate the attempts column (Lynx's live store); add it
            # once. Detect the missing column explicitly so a genuine migration
            # failure is visible instead of being swallowed (#1204, Aria HOLD 4).
            existing = {row[1] for row in conn.execute("PRAGMA table_info(events);")}
            if "attempts" not in existing:
                conn.execute("ALTER TABLE events ADD COLUMN attempts INTEGER DEFAULT 0;")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_timestamp ON events (timestamp);")
            
            # Find highest sequence for current boot
            cur = conn.execute(
                "SELECT event_id FROM events WHERE event_id LIKE ? ORDER BY rowid DESC LIMIT 1;",
                (f"{self.noob_name}-{self.boot_id}-%",)
            )
            row = cur.fetchone()
            if row:
                try:
                    self._seq = int(row[0].split("-")[-1])
                except (ValueError, IndexError):
                    self._seq = 0

    def generate_id(self) -> str:
        self._seq += 1
        return f"{self.noob_name}-{self.boot_id}-{self._seq:08d}"

    def capture(self, raw_text: str, origin: str, priority: int = 0, state: str = "captured", reason: Optional[str] = None) -> EventRecord:
        """Atomically persist a raw event before any downstream processing."""
        event_id = self.generate_id()
        now = time.time()
        record = EventRecord(
            event_id=event_id,
            timestamp=now,
            raw_text=raw_text,
            state=state,
            origin=origin,
            priority=priority,
            reason=reason
        )
        with self._get_connection() as conn:
            conn.execute(
                """INSERT INTO events (event_id, timestamp, raw_text, state, origin, priority, reason, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?);""",
                (record.event_id, record.timestamp, record.raw_text, record.state, record.origin, record.priority, record.reason, now)
            )
        return record

    def mark_ignored(self, event_id: str, reason: str) -> None:
        """Mark an event as explicitly ignored (touch debounce, duplicate, etc.)."""
        with self._get_connection() as conn:
            conn.execute("UPDATE events SET state = 'ignored', reason = ? WHERE event_id = ?;", (reason, event_id))

    def mark_delivered(self, event_ids: List[str], batch_id: str) -> None:
        """Mark a list of events as dispatched to an inference window.
        Terminal states (acked, ignored, gave_up) are never overwritten, so a
        stale delivery cannot resurrect a settled event (#1204, Council #3)."""
        if not event_ids:
            return
        with self._get_connection() as conn:
            conn.executemany(
                "UPDATE events SET state = 'delivered', batch_id = ? "
                "WHERE event_id = ? AND state NOT IN ('acked', 'ignored', 'gave_up');",
                [(batch_id, eid) for eid in event_ids]
            )

    def ack(self, event_ids: List[str]) -> None:
        """Acknowledge completed processing by the agent worker.
        Terminal states (acked, ignored, gave_up) are never overwritten, so a
        stale success cannot turn a 'gave_up' event back into 'acked'
        (#1204, Council #3)."""
        if not event_ids:
            return
        with self._get_connection() as conn:
            conn.executemany(
                "UPDATE events SET state = 'acked' "
                "WHERE event_id = ? AND state NOT IN ('acked', 'ignored', 'gave_up');",
                [(eid,) for eid in event_ids])

    def record_failure(self, event_ids: List[str], reason: str, cap: int = 3) -> List[str]:
        """Council #3 (#1204): a job that failed does not ack its events.

        Count the failure per event; once an event has failed ``cap`` times,
        mark it 'gave_up' - a visible, auditable terminal state (never 'acked')
        so a poison event is not retried forever. Until the cap the event simply
        stays unacked. This only makes that unacked state durable and bounds the
        retries; automatic redelivery of delivered-but-unacked events is a
        separate deferred change (NA-14), not wired up here. Terminal events
        (acked, ignored, gave_up) are never re-counted (#1204, Aria HOLD 2)."""
        if not event_ids:
            return []
        gave_up = []
        with self._get_connection() as conn:
            for eid in event_ids:
                row = conn.execute("SELECT state FROM events WHERE event_id = ?", (eid,)).fetchone()
                if not row or row[0] in ("acked", "ignored", "gave_up"):
                    continue  # unknown or already settled: never re-count it
                conn.execute("UPDATE events SET attempts = attempts + 1 WHERE event_id = ?", (eid,))
                count = conn.execute("SELECT attempts FROM events WHERE event_id = ?", (eid,)).fetchone()[0]
                if count >= cap:
                    conn.execute("UPDATE events SET state = 'gave_up', reason = ? WHERE event_id = ?;", (reason, eid))
                    gave_up.append(eid)
        return gave_up

    def get_pending(self, limit: int = 100) -> List[EventRecord]:
        """Fetch unhandled events (captured, delivered but unacknowledged)."""
        with self._get_connection() as conn:
            cur = conn.execute(
                """SELECT event_id, timestamp, raw_text, state, origin, priority, reason, batch_id
                   FROM events WHERE state IN ('captured', 'delivered') ORDER BY rowid ASC LIMIT ?;""",
                (limit,)
            )
            rows = cur.fetchall()
            return [
                EventRecord(
                    event_id=r[0], timestamp=r[1], raw_text=r[2], state=r[3],
                    origin=r[4], priority=r[5], reason=r[6], batch_id=r[7]
                )
                for r in rows
            ]

    def get_delivered(self, limit: int = 100, after_rowid: int = 0) -> List[tuple]:
        """Fetch delivered-only events paginated by rowid (#1372 liveness).

        Returns [(rowid, EventRecord), ...] so callers can advance `after_rowid`
        past held or active events without starvation by older captured or held rows.
        """
        with self._get_connection() as conn:
            cur = conn.execute(
                """SELECT rowid, event_id, timestamp, raw_text, state, origin, priority, reason, batch_id
                   FROM events WHERE state = 'delivered' AND rowid > ?
                   ORDER BY rowid ASC LIMIT ?;""",
                (int(after_rowid), int(limit)),
            )
            rows = cur.fetchall()
            return [
                (
                    int(r[0]),
                    EventRecord(
                        event_id=r[1], timestamp=r[2], raw_text=r[3], state=r[4],
                        origin=r[5], priority=r[6], reason=r[7], batch_id=r[8],
                    ),
                )
                for r in rows
            ]

    def mark_unresolved(self, event_ids: List[str], reason: str = "no_pattern") -> None:
        """Mark events as unresolved when no pattern matches (NA-30)."""
        if not event_ids:
            return
        with self._get_connection() as conn:
            conn.executemany(
                "UPDATE events SET state = 'unresolved', reason = ? WHERE event_id = ?;",
                [(reason, eid) for eid in event_ids]
            )

    def get_unresolved(self, limit: int = 100) -> List[EventRecord]:
        """Fetch unresolved events retained for learning or review (NA-30)."""
        with self._get_connection() as conn:
            cur = conn.execute(
                """SELECT event_id, timestamp, raw_text, state, origin, priority, reason, batch_id
                   FROM events WHERE state = 'unresolved' ORDER BY rowid ASC LIMIT ?;""",
                (limit,)
            )
            rows = cur.fetchall()
            return [
                EventRecord(
                    event_id=r[0], timestamp=r[1], raw_text=r[2], state=r[3],
                    origin=r[4], priority=r[5], reason=r[6], batch_id=r[7]
                )
                for r in rows
            ]

    def captured_ids_for(self, raw_lines: List[str], since: float) -> List[str]:
        """NA-14: for each raw line, the oldest still-'captured' event with exactly that text
        since ``since`` (epoch seconds). Each ID is returned at most once, so two identical
        lines map to two events. Marking them delivered takes them out of later lookups."""
        found: List[str] = []
        with self._get_connection() as conn:
            for raw in raw_lines:
                placeholders = ",".join("?" * len(found))
                exclude = f" AND event_id NOT IN ({placeholders})" if found else ""
                row = conn.execute(
                    "SELECT event_id FROM events WHERE state = 'captured' AND raw_text = ? "
                    f"AND timestamp >= ?{exclude} ORDER BY rowid ASC LIMIT 1;",
                    (raw, since, *found)).fetchone()
                if row:
                    found.append(row[0])
        return found

    def ignore_raw(self, raw: str, reason: str, since: float) -> Optional[str]:
        """NA-13: mark the newest still-'captured' event with exactly this text as ignored."""
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT event_id FROM events WHERE state = 'captured' AND raw_text = ? AND timestamp >= ? "
                "ORDER BY rowid DESC LIMIT 1;", (raw, since)).fetchone()
            if not row:
                return None
            conn.execute("UPDATE events SET state = 'ignored', reason = ? WHERE event_id = ?;", (reason, row[0]))
            return row[0]

    def prune(self, older_than: float) -> int:
        """Delete events created before ``older_than`` (epoch seconds). Opt-in
        retention: autonomyd calls it only when ``events.retain_days`` is set."""
        with self._get_connection() as conn:
            return conn.execute("DELETE FROM events WHERE created_at < ?;", (older_than,)).rowcount

    def count_by_state(self) -> Dict[str, int]:
        with self._get_connection() as conn:
            cur = conn.execute("SELECT state, COUNT(*) FROM events GROUP BY state;")
            return dict(cur.fetchall())
