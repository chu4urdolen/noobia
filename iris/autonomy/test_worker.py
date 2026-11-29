"""Iris worker preserves jobs through inference failure and worker restart."""

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from worker import run_one  # noqa: E402
from agent.jobqueue import JobQueue  # noqa: E402


class WorkerTest(unittest.TestCase):
    def test_failure_requeues_and_success_completes(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            queue = JobQueue(state / "jobs")
            job_id = queue.create_job("SENSE: USB lost", event_ids=["iris-e1"])
            result = run_one(state, inference=lambda _: (_ for _ in ()).throw(OSError()))
            self.assertEqual(result["state"], "retry")
            self.assertEqual(queue.status(job_id)["status"], "pending")
            self.assertEqual(run_one(state, inference=lambda _: "I noticed.")["state"], "idle")
            with queue._locked():
                pending = queue._path(job_id, "pending")
                import json
                data = json.loads(pending.read_text())
                data["not_before_ns"] = 0
                queue._write(pending, data)
            self.assertEqual(run_one(state, inference=lambda _: "I noticed.")["state"], "completed")
            self.assertTrue(queue.status(job_id)["ok"])


if __name__ == "__main__":
    unittest.main()
