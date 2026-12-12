"""Reconciled, bounded, idempotent replay of delivered-but-unacked events (#1372).

Invariants (Council #3, Aria + Dushich):
  1. Operates strictly on `state == 'delivered'` events (never touches 'captured',
     never promotes terminal 'gave_up' events).
  2. Never runs during or after a planned stop (`stopping=True` or `stop_file` present).
  3. Reconciles done(ok=True) -> ack crashes by acking those delivered events directly
     without replaying them.
  4. Skips events already referenced by any active (pending or running) job, so repeated
     startup/idle reconciliation never creates duplicate jobs.
  5. Conservative zero-repeat rule: if ANY prior job referencing an event dispatched ANY
     tool/speech call (present in ActionLedger), the event is durably recorded in
     `held_events` (`held_after_tool_dispatch`) and NEVER automatically replayed.
  6. Automatic replay runs only for remaining delivered events whose prior jobs dispatched
     zero tools, reconstructing a bounded SENSE prompt from `EventRecord.raw_text` via
     `merge_sense_prompts` with the exact stable `event_ids`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

try:
    from autonomy.agent.action_ledger import ActionLedger
    from autonomy.agent.jobqueue import JobQueue, merge_sense_prompts
except ImportError:
    from common.autonomy.agent.action_ledger import ActionLedger  # type: ignore
    from common.autonomy.agent.jobqueue import JobQueue, merge_sense_prompts  # type: ignore


def _read_job_json(path: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _scan_queue_jobs(jobs_dir: Path, dispatched_jobs: Set[str]) -> tuple[Set[str], Set[str], Dict[str, str]]:
    """Scan JobQueue files to map event IDs to active, done(ok=True), and dispatched jobs."""
    active_eids: Set[str] = set()
    done_ok_eids: Set[str] = set()
    dispatched_eids: Dict[str, str] = {}

    if not jobs_dir.is_dir():
        return active_eids, done_ok_eids, dispatched_eids

    for pattern in ("*.pending", "*.running"):
        for path in sorted(jobs_dir.glob(pattern)):
            data = _read_job_json(path)
            if not data:
                continue
            job_id = str(data.get("id") or path.stem)
            eids = [str(e) for e in (data.get("event_ids") or []) if e]
            active_eids.update(eids)
            if job_id in dispatched_jobs:
                for eid in eids:
                    dispatched_eids.setdefault(eid, job_id)

    for path in sorted(jobs_dir.glob("*.done")):
        data = _read_job_json(path)
        if not data:
            continue
        job_id = str(data.get("id") or path.stem)
        eids = [str(e) for e in (data.get("event_ids") or []) if e]
        if data.get("ok") is True:
            done_ok_eids.update(eids)
        if job_id in dispatched_jobs:
            for eid in eids:
                dispatched_eids.setdefault(eid, job_id)

    return active_eids, done_ok_eids, dispatched_eids


def reconcile_and_replay(
    event_store: Any,
    job_queue: JobQueue,
    ledger: Optional[ActionLedger] = None,
    *,
    limit: int = 50,
    max_events_per_job: int = 10,
    max_prompt_bytes: int = 7800,
    stopping: bool = False,
    stop_file: Optional[Path] = None,
) -> Dict[str, Any]:
    """Reconcile delivered-but-unacked events against queue + ledger and replay safe ones."""
    summary: Dict[str, Any] = {
        "skipped_stopped": False,
        "acked_from_done": [],
        "skipped_active": [],
        "already_held": [],
        "held_after_tool_dispatch": [],
        "replayed_jobs": [],
        "replayed_events": [],
    }
    if stopping or (stop_file is not None and Path(stop_file).exists()):
        summary["skipped_stopped"] = True
        return summary

    dispatched_jobs = ledger.dispatched_job_ids() if ledger is not None else set()
    held_already = ledger.held_event_ids() if ledger is not None else set()
    jobs_dir = Path(getattr(job_queue, "root", None) or job_queue.jobs_dir)
    active_eids, done_ok_eids, dispatched_eids = _scan_queue_jobs(jobs_dir, dispatched_jobs)

    # Paginated delivered-only scan (#1372 liveness): never scan 'captured' rows and never
    # let older held/active rows consume the actionable budget and starve later events.
    to_ack: List[str] = []
    replayable: List[Any] = []
    page_size = max(1, int(limit))
    action_cap = max(1, int(limit))
    cursor = 0

    while len(to_ack) + len(replayable) < action_cap:
        page = event_store.get_delivered(limit=page_size, after_rowid=cursor)
        if not page:
            break
        for rowid, rec in page:
            cursor = rowid
            if getattr(rec, "state", None) != "delivered":
                continue
            eid = rec.event_id
            if eid in done_ok_eids:
                to_ack.append(eid)
            elif eid in active_eids:
                summary["skipped_active"].append(eid)
            elif eid in held_already:
                summary["already_held"].append(eid)
            elif eid in dispatched_eids:
                if ledger is not None:
                    ledger.hold_events([eid], dispatched_eids[eid], reason="held_after_tool_dispatch")
                held_already.add(eid)
                summary["held_after_tool_dispatch"].append(eid)
            else:
                replayable.append(rec)
            if len(to_ack) + len(replayable) >= action_cap:
                break
        if len(page) < page_size:
            break

    if not to_ack and not replayable:
        return summary

    if to_ack:
        # EventStore.ack() guards `AND state != 'gave_up'`, never promoting terminal gave_up.
        event_store.ack(to_ack)
        summary["acked_from_done"] = to_ack

    # Group replayable events by batch_id (preserving order) and cap each replay job.
    groups: Dict[str, List[Any]] = {}
    for rec in replayable:
        key = str(rec.batch_id or f"single:{rec.event_id}")
        groups.setdefault(key, []).append(rec)

    cap = max(1, int(max_events_per_job))
    for group in groups.values():
        for i in range(0, len(group), cap):
            chunk = group[i : i + cap]
            eids = [r.event_id for r in chunk]
            prompts = [f"SENSE: {str(r.raw_text or '').strip()}" for r in chunk if str(r.raw_text or "").strip()]
            prompt = merge_sense_prompts(prompts, max_bytes=max_prompt_bytes) if prompts else "SENSE: (replayed event)"
            job_id = job_queue.create_job(prompt, event_ids=eids)
            summary["replayed_jobs"].append(job_id)
            summary["replayed_events"].extend(eids)

    return summary
