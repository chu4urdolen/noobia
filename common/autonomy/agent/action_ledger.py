"""Durable pre-call action ledger and held-event registry (Council #3, #1372/#1390).

Records every tool/speech invocation under a job BEFORE dispatch in SQLite
(WAL + synchronous=FULL) so timeout retries, startup orphan recovery, and
delivered-event replay never repeat a physical action or speech after a crash.

Conservative zero-repeat rule:
  - Any invocation under a job writes a 'pending' receipt keyed by (job_id, call_id)
    before executing the tool, then updates to 'ok' or 'failed' with the result JSON.
  - Re-entering an existing (job_id, call_id) returns the cached result for 'ok'/'failed',
    or marks 'ambiguous' and refuses re-execution for 'pending'/'ambiguous'.
  - Any job with ANY receipt in action_receipts (pending/ambiguous/ok/failed) is barred
    from automatic timeout retry, startup orphan requeue, and automatic event replay; its
    events are durably recorded in held_events (held_after_tool_dispatch) for review.
"""

from __future__ import annotations

from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple


def args_digest(arguments: Any) -> str:
    try:
        raw = json.dumps(arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    except (TypeError, ValueError):
        raw = repr(arguments)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class ActionLedger:
    """SQLite-backed pre-call action ledger and durable held-event store."""

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=FULL;")
        return conn

    def _init_db(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS action_receipts (
                    job_id TEXT NOT NULL,
                    call_id TEXT NOT NULL,
                    tool TEXT NOT NULL,
                    args_sha256 TEXT NOT NULL,
                    state TEXT NOT NULL,
                    result_json TEXT,
                    started_at REAL NOT NULL,
                    finished_at REAL,
                    PRIMARY KEY (job_id, call_id)
                );
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_receipts_job ON action_receipts(job_id);")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS held_events (
                    event_id TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    held_at REAL NOT NULL
                );
            """)
            conn.commit()

    def begin(self, job_id: str, call_id: str, tool: str, arguments: Any) -> Tuple[str, Optional[Dict[str, Any]]]:
        """Durably record a pre-call 'pending' receipt before tool dispatch.

        Returns:
          ("run", None)       — fresh call recorded as 'pending'; safe to execute.
          ("cached", result)  — already completed ('ok'/'failed'); do not re-execute.
          ("held", error_obj) — prior call interrupted ('pending'/'ambiguous'); marked
                                'ambiguous' and refused to prevent repeating action.
        """
        if not job_id or not call_id:
            raise ValueError("job_id and call_id are required")
        digest = args_digest(arguments)
        now = time.time()
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE;")
            row = conn.execute(
                "SELECT state, result_json FROM action_receipts WHERE job_id = ? AND call_id = ?;",
                (job_id, call_id),
            ).fetchone()
            if row is not None:
                state, result_json = row[0], row[1]
                if state in ("ok", "failed"):
                    conn.commit()
                    try:
                        parsed = json.loads(result_json) if result_json else {"ok": state == "ok"}
                    except ValueError:
                        parsed = {"ok": state == "ok"}
                    return "cached", parsed
                # Prior dispatch did not finish: mark ambiguous and refuse repeat.
                conn.execute(
                    "UPDATE action_receipts SET state = 'ambiguous', finished_at = ? "
                    "WHERE job_id = ? AND call_id = ?;",
                    (now, job_id, call_id),
                )
                conn.commit()
                return "held", {
                    "ok": False,
                    "ambiguous": True,
                    "error": "prior tool invocation interrupted before completion; held for review",
                }
            conn.execute(
                "INSERT INTO action_receipts (job_id, call_id, tool, args_sha256, state, started_at) "
                "VALUES (?, ?, ?, ?, 'pending', ?);",
                (job_id, call_id, tool, digest, now),
            )
            conn.commit()
            return "run", None

    def finish(self, job_id: str, call_id: str, result: Dict[str, Any]) -> None:
        """Record terminal outcome ('ok' or 'failed') after a tool returns."""
        state = "ok" if isinstance(result, dict) and result.get("ok") else "failed"
        try:
            encoded = json.dumps(result, ensure_ascii=False)[:16000]
        except (TypeError, ValueError):
            encoded = json.dumps({"ok": state == "ok"})
        with closing(self._connect()) as conn:
            conn.execute(
                "UPDATE action_receipts SET state = ?, result_json = ?, finished_at = ? "
                "WHERE job_id = ? AND call_id = ?;",
                (state, encoded, time.time(), job_id, call_id),
            )
            conn.commit()

    def has_any_dispatch(self, job_id: str) -> bool:
        """True if `job_id` has ANY tool/speech receipt (pending, ambiguous, ok, or failed)."""
        if not job_id:
            return False
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT 1 FROM action_receipts WHERE job_id = ? LIMIT 1;", (job_id,)
            ).fetchone()
            return row is not None

    def dispatched_job_ids(self) -> Set[str]:
        """Return every job_id that has at least one tool/speech receipt."""
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT DISTINCT job_id FROM action_receipts;").fetchall()
            return {r[0] for r in rows}

    def mark_job_pending_ambiguous(self, job_id: str) -> int:
        """Transition any 'pending' receipts for a crashed/timed-out job to 'ambiguous'."""
        if not job_id:
            return 0
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "UPDATE action_receipts SET state = 'ambiguous', finished_at = ? "
                "WHERE job_id = ? AND state = 'pending';",
                (time.time(), job_id),
            )
            conn.commit()
            return cur.rowcount

    def hold_events(
        self,
        event_ids: Iterable[str],
        job_id: str,
        reason: str = "held_after_tool_dispatch",
    ) -> List[str]:
        """Durably record events held from automatic replay; returns newly held IDs."""
        eids = [str(e) for e in event_ids if e]
        if not eids:
            return []
        now = time.time()
        newly_held: List[str] = []
        with closing(self._connect()) as conn:
            for eid in eids:
                cur = conn.execute(
                    "INSERT OR IGNORE INTO held_events (event_id, job_id, reason, held_at) "
                    "VALUES (?, ?, ?, ?);",
                    (eid, job_id or "", reason, now),
                )
                if cur.rowcount:
                    newly_held.append(eid)
            conn.commit()
        return newly_held

    def held_event_ids(self) -> Set[str]:
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT event_id FROM held_events;").fetchall()
            return {r[0] for r in rows}

    def list_held(self) -> List[Dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT event_id, job_id, reason, held_at FROM held_events ORDER BY held_at ASC;"
            ).fetchall()
            return [
                {"event_id": r[0], "job_id": r[1], "reason": r[2], "held_at": r[3]}
                for r in rows
            ]
