"""Offline checks for Iris's private autonomy queue adapter."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "common" / "autonomy"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent_link import make_message
from iris_adapter import IrisAdapter


class IrisAdapterTest(unittest.TestCase):
    def test_message_is_durable_and_deduplicated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            adapter = IrisAdapter(root / "adapter", kill_switch=root / "disable",
                                  log=lambda _: None)
            message = make_message("iris", "ranker", "observation",
                                   "A light changed", evidence=["sensor=light"],
                                   event_ids=["iris-event-1"])
            self.assertEqual(adapter.deliver(message)["status"], "delivered")
            self.assertEqual(adapter.deliver(message)["status"], "duplicate")
            jobs = list((root / "jobs").glob("*.pending"))
            self.assertEqual(len(jobs), 1)
            job_id, prompt = adapter.queue.claim_next()
            self.assertIn("A light changed", prompt)
            self.assertIn("sensor=light", prompt)
            self.assertEqual(adapter.queue.get_event_ids(job_id), ["iris-event-1"])

    def test_kill_switch_blocks_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            adapter = IrisAdapter(root / "adapter", kill_switch=root / "disable",
                                  log=lambda _: None)
            (root / "disable").touch()
            message = make_message("iris", "ranker", "observation", "hello")
            self.assertEqual(adapter.deliver(message)["status"], "disabled")
            self.assertFalse(list((root / "jobs").glob("*.pending")))

    def test_crash_between_queue_write_and_adapter_receipt_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            message = make_message("iris", "ranker", "observation", "Link down",
                                   event_ids=["iris-event-2"])
            adapter = IrisAdapter(root / "adapter", kill_switch=root / "disable",
                                  log=lambda _: None)
            adapter._send(message)  # queue file survives; adapter receipt was not written
            resumed = IrisAdapter(root / "adapter", kill_switch=root / "disable",
                                   log=lambda _: None)
            self.assertEqual(resumed.deliver(message)["status"], "delivered")
            self.assertEqual(len(list((root / "jobs").glob("*.pending"))), 1)


if __name__ == "__main__":
    unittest.main()
