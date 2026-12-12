"""Crash, ledger, and idempotent delivered-event replay tests (#1372/#1390)."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

NOOBIA = Path(__file__).resolve().parents[3]
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))
AUTONOMY = NOOBIA / "common/autonomy"
if str(AUTONOMY) not in sys.path:
    sys.path.insert(0, str(AUTONOMY))

from common.autonomy.events import EventStore  # noqa: E402
from common.autonomy.agent.action_ledger import ActionLedger  # noqa: E402
from common.autonomy.agent import agent as agent_mod  # noqa: E402
from common.autonomy.agent.jobqueue import JobQueue  # noqa: E402
from common.autonomy.agent.replay import reconcile_and_replay  # noqa: E402
from common.autonomy.agent import worker  # noqa: E402


class ReplayAndLedgerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="noobia-replay-test-"))
        self.events_db = self.tmp / "events.db"
        self.jobs_dir = self.tmp / "jobs"
        self.ledger_db = self.tmp / "action_ledger.sqlite3"
        self.stop_file = self.tmp / "stop"
        self.store = EventStore(str(self.events_db), noob_name="iris")
        self.queue = JobQueue(self.jobs_dir)
        self.ledger = ActionLedger(self.ledger_db)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _add_delivered(self, raw_text: str, batch_id: str = "batch-1") -> str:
        rec = self.store.capture(raw_text, origin="iris_esp", priority=20)
        self.store.mark_delivered([rec.event_id], batch_id=batch_id)
        return rec.event_id

    def test_catalog_run_ledgers_model_and_local_speech_calls(self):
        cat = agent_mod.Catalog(self.tmp)
        dispatched = []

        def fake_dispatch(name, arguments, exclude=frozenset()):
            dispatched.append((name, arguments))
            return {"ok": True, "tool": name}

        with mock.patch.object(cat, "_dispatch_unchecked", side_effect=fake_dispatch), \
             mock.patch.dict(os.environ, {
                 "NOOBIA_AGENT_JOB_ID": "job-1111",
                 "NOOBIA_ACTION_LEDGER": str(self.ledger_db),
             }):
            # 1. Model tool call with explicit call_id.
            r1 = cat.run("led_rgb", {"red": 5, "green": 0, "blue": 0}, call_id="call_abc")
            self.assertTrue(r1["ok"])
            # Re-entering same (job_id, call_id) returns cached result without re-running tool.
            r1_dup = cat.run("led_rgb", {"red": 5, "green": 0, "blue": 0}, call_id="call_abc")
            self.assertTrue(r1_dup["ok"])
            self.assertEqual(len(dispatched), 1)

            # 2. Generated speech call with NO model call_id gets a local durable call_id.
            r2 = cat.run("speak", {"text": "Hello Noobia"})
            self.assertTrue(r2["ok"])
            self.assertEqual(len(dispatched), 2)
            self.assertTrue(self.ledger.has_any_dispatch("job-1111"))

            # 3. Interrupted ('pending') call is marked ambiguous and refused on re-entry.
            act, _ = self.ledger.begin("job-1111", "call_crash", "led_rgb", {"red": 1})
            self.assertEqual(act, "run")
            r3 = cat.run("led_rgb", {"red": 1}, call_id="call_crash")
            self.assertFalse(r3["ok"])
            self.assertTrue(r3.get("ambiguous"))
            self.assertEqual(len(dispatched), 2)  # never executed again

    def test_replay_only_delivered_and_never_captured_or_gave_up(self):
        captured_id = self.store.capture("captured only", origin="iris_esp", priority=10).event_id
        delivered_id = self._add_delivered("Motion near window", batch_id="b-motion")
        gave_up_id = self._add_delivered("Poison event", batch_id="b-poison")
        self.store.record_failure([gave_up_id], "job_failed", 1)

        res = reconcile_and_replay(self.store, self.queue, self.ledger)
        self.assertEqual(res["replayed_events"], [delivered_id])
        self.assertEqual(len(res["replayed_jobs"]), 1)
        self.assertNotIn(captured_id, res["replayed_events"])
        self.assertNotIn(gave_up_id, res["replayed_events"])

        # Replayed job carries exact stable event_id and reconstructed SENSE prompt.
        jid = res["replayed_jobs"][0]
        self.assertEqual(self.queue.get_event_ids(jid), [delivered_id])
        pending = list(self.jobs_dir.glob("*.pending"))
        self.assertEqual(len(pending), 1)
        self.assertIn("Motion near window", pending[0].read_text(encoding="utf-8"))

    def test_repeated_reconciliation_creates_no_duplicate_jobs(self):
        eid = self._add_delivered("Light shifted dark to bright", batch_id="b-light")
        r1 = reconcile_and_replay(self.store, self.queue, self.ledger)
        r2 = reconcile_and_replay(self.store, self.queue, self.ledger)
        r3 = reconcile_and_replay(self.store, self.queue, self.ledger)

        self.assertEqual(len(r1["replayed_jobs"]), 1)
        self.assertEqual(r2["replayed_jobs"], [])
        self.assertEqual(r2["skipped_active"], [eid])
        self.assertEqual(r3["replayed_jobs"], [])
        self.assertEqual(len(list(self.jobs_dir.glob("*.pending"))), 1)

    def test_done_ok_crash_reconciles_without_replay_and_never_promotes_gave_up(self):
        ok_eid = self._add_delivered("Sound ambient to active", batch_id="b-ok")
        gave_up_eid = self._add_delivered("Already gave up", batch_id="b-gu")
        self.store.record_failure([gave_up_eid], "job_failed", 1)

        # Simulate crash between queue.finish(ok=True) and ack_events().
        jid = self.queue.create_job("SENSE: Sound ambient to active", event_ids=[ok_eid, gave_up_eid])
        claimed = self.queue.claim_next()
        self.assertIsNotNone(claimed)
        self.queue.finish(jid, True, "Done")

        res = reconcile_and_replay(self.store, self.queue, self.ledger)
        self.assertEqual(res["acked_from_done"], [ok_eid])
        self.assertEqual(res["replayed_jobs"], [])
        import sqlite3
        with sqlite3.connect(self.events_db) as conn:
            st_ok = conn.execute("SELECT state FROM events WHERE event_id = ?", (ok_eid,)).fetchone()[0]
            st_gu = conn.execute("SELECT state FROM events WHERE event_id = ?", (gave_up_eid,)).fetchone()[0]
        self.assertEqual(st_ok, "acked")
        self.assertEqual(st_gu, "gave_up")

    def test_any_tool_dispatch_holds_event_across_replay_timeout_and_orphan(self):
        # (a) Delivered event whose prior failed job dispatched a tool -> held durably, never replayed.
        eid_a = self._add_delivered("Ultrasonic near", batch_id="b-tool")
        jid_a = self.queue.create_job("SENSE: Ultrasonic near", event_ids=[eid_a])
        self.queue.claim_next()
        self.ledger.begin(jid_a, "call-1", "led_rgb", {"red": 10})
        self.ledger.finish(jid_a, "call-1", {"ok": True})
        self.queue.finish(jid_a, False, "Crashed after tool")

        r1 = reconcile_and_replay(self.store, self.queue, self.ledger)
        self.assertEqual(r1["held_after_tool_dispatch"], [eid_a])
        self.assertEqual(r1["replayed_jobs"], [])
        self.assertIn(eid_a, self.ledger.held_event_ids())
        # Repeated reconciliation keeps it held and creates no jobs.
        r2 = reconcile_and_replay(self.store, self.queue, self.ledger)
        self.assertEqual(r2["already_held"], [eid_a])
        self.assertEqual(r2["replayed_jobs"], [])

        # (b) Startup orphan recovery holds any *.running orphan that dispatched a tool.
        eid_b = self._add_delivered("IR remote press", batch_id="b-orphan")
        jid_b = self.queue.create_job("SENSE: IR remote press", event_ids=[eid_b])
        self.queue.claim_next()  # leaves jid_b in *.running
        self.ledger.begin(jid_b, "local-1-speak", "speak", {"text": "Saw IR"})

        prev_settings = worker._SETTINGS
        try:
            worker.use(worker.WorkerSettings(
                name="iris",
                jobs=self.jobs_dir,
                events_db=self.events_db,
                action_ledger=self.ledger_db,
                stop_file=self.stop_file,
            ))
            worker.recover_orphans(self.queue)
        finally:
            worker._SETTINGS = prev_settings

        self.assertIn(eid_b, self.ledger.held_event_ids())
        r3 = reconcile_and_replay(self.store, self.queue, self.ledger)
        self.assertEqual(r3["replayed_jobs"], [])

    def test_worker_timeout_does_not_requeue_after_tool_dispatch(self):
        eid = self._add_delivered("Motion detected", batch_id="b-to")
        jid = self.queue.create_job("SENSE: Motion detected", event_ids=[eid])
        claimed = self.queue.claim_next()
        self.assertIsNotNone(claimed)
        self.ledger.begin(jid, "call-to", "led_rgb", {"red": 4})

        class SlowProc:
            pid = 999999

            def poll(self):
                return None

            def communicate(self, input=None, timeout=None):
                if timeout is not None:
                    raise worker.subprocess.TimeoutExpired(cmd=["agent"], timeout=timeout)
                return b"", b""

        prev_settings = worker._SETTINGS
        prev_stopping = worker.stopping
        try:
            worker.stopping = False
            worker.use(worker.WorkerSettings(
                name="iris",
                jobs=self.jobs_dir,
                events_db=self.events_db,
                action_ledger=self.ledger_db,
                stop_file=self.stop_file,
                max_job_retries=3,
                timeout_s=1,
            ))
            with mock.patch.object(worker.subprocess, "Popen", return_value=SlowProc()), \
                 mock.patch.object(worker.os, "killpg"), \
                 mock.patch.object(worker, "agent_command", return_value=["/bin/true"]), \
                 mock.patch.object(worker, "agent_privileges", return_value={}):
                worker.run_job(self.queue, jid, "SENSE: Motion detected")
        finally:
            worker._SETTINGS = prev_settings
            worker.stopping = prev_stopping

        # Must NOT be requeued to *.pending; must be in *.done and event held.
        self.assertEqual(list(self.jobs_dir.glob("*.pending")), [])
        self.assertTrue((self.jobs_dir / f"{jid}.done").exists())
        self.assertIn(eid, self.ledger.held_event_ids())

    def test_no_replay_after_planned_stop_or_stop_file(self):
        self._add_delivered("Motion while stopping", batch_id="b-stop")

        r1 = reconcile_and_replay(self.store, self.queue, self.ledger, stopping=True)
        self.assertTrue(r1["skipped_stopped"])
        self.assertEqual(r1["replayed_jobs"], [])

        self.stop_file.write_text("stopped\n", encoding="utf-8")
        r2 = reconcile_and_replay(self.store, self.queue, self.ledger, stop_file=self.stop_file)
        self.assertTrue(r2["skipped_stopped"])
        self.assertEqual(r2["replayed_jobs"], [])

    def test_no_starvation_behind_captured_and_held_events(self):
        # >50 older captured events + >50 older held delivered events before 1 eligible delivered event.
        for i in range(60):
            self.store.capture(f"captured-{i}", origin="iris_esp", priority=10)
        held_ids = []
        for i in range(60):
            eid = self._add_delivered(f"held-{i}", batch_id=f"b-held-{i}")
            held_ids.append(eid)
        self.ledger.hold_events(held_ids, "prior-job-dispatched", reason="held_after_tool_dispatch")

        eligible_id = self._add_delivered("Eligible event after 120 blockers", batch_id="b-eligible")

        res = reconcile_and_replay(self.store, self.queue, self.ledger, limit=50)
        self.assertEqual(res["replayed_events"], [eligible_id])
        self.assertEqual(len(res["replayed_jobs"]), 1)
        self.assertEqual(len(res["already_held"]), 60)
        self.assertEqual(self.queue.get_event_ids(res["replayed_jobs"][0]), [eligible_id])


if __name__ == "__main__":
    unittest.main()
