"""Iris worker preserves jobs through inference failure and worker restart."""

import sys
import sqlite3
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from worker import run_one  # noqa: E402
from agent.jobqueue import JobQueue  # noqa: E402


class WorkerTest(unittest.TestCase):
    def test_direct_launch_imports_iris_memory(self):
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        code = ("import runpy; m=runpy.run_path(" + repr(str(HERE / "worker.py")) +
                ", run_name='import_check'); print(m['memory_connect'].__code__.co_filename)")
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run([sys.executable, "-c", code], cwd=tmp, env=env,
                                    capture_output=True, text=True, timeout=10, check=True)
        self.assertEqual(result.stdout.strip(), str(HERE / "memory.py"))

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

    def test_action_is_durable_and_requires_physical_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            senses = root / "senses.sqlite3"
            with sqlite3.connect(senses) as db:
                db.execute("CREATE TABLE events(id TEXT PRIMARY KEY,source TEXT)")
                db.execute("INSERT INTO events VALUES('iris-e1','iris.esp32')")
                db.execute("INSERT INTO events VALUES('iris-e2','iris.action')")
            queue = JobQueue(root / "jobs")
            choice = '{"response":"I noticed the sound.","action":{"name":"led_rgb","args":{"red":4,"green":0,"blue":0}}}'
            calls = []
            def action(job_id, name, args, **kwargs):
                calls.append((job_id, name, args))
                return {"state": "ok"}
            first = queue.create_job("SENSE: sound", event_ids=["iris-e1"])
            result = run_one(root, inference=lambda _: choice, senses_path=senses,
                             action_executor=action)
            self.assertEqual(result["state"], "completed")
            self.assertEqual(calls[0][0], first)
            queue.create_job("SENSE: action result", event_ids=["iris-e2"])
            result = run_one(root, inference=lambda _: choice, senses_path=senses,
                             action_executor=action)
            self.assertEqual(result["state"], "completed")
            self.assertEqual(len(calls), 1)

    def test_action_retry_reuses_persisted_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            senses = root / "senses.sqlite3"
            with sqlite3.connect(senses) as db:
                db.execute("CREATE TABLE events(id TEXT PRIMARY KEY,source TEXT)")
                db.execute("INSERT INTO events VALUES('iris-e1','iris.esp32')")
            queue = JobQueue(root / "jobs")
            job_id = queue.create_job("SENSE: sound", event_ids=["iris-e1"])
            choice = '{"response":"Sound heard.","action":{"name":"status","args":{}}}'
            inferred = []
            acted = []
            def inference(_):
                inferred.append(1)
                return choice
            def action(action_id, name, args, **kwargs):
                acted.append(action_id)
                if len(acted) == 1:
                    raise OSError("feedback unavailable")
                return {"state": "ok"}
            self.assertEqual(run_one(root, inference=inference, senses_path=senses,
                                     action_executor=action)["state"], "retry")
            with queue._locked():
                pending = queue._path(job_id, "pending")
                import json
                data = json.loads(pending.read_text())
                data["not_before_ns"] = 0
                queue._write(pending, data)
            self.assertEqual(run_one(root, inference=inference, senses_path=senses,
                                     action_executor=action)["state"], "completed")
            self.assertEqual(len(inferred), 1)
            self.assertEqual(acted, [job_id, job_id])


if __name__ == "__main__":
    unittest.main()
