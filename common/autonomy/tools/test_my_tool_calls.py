"""A Noob reads their own list of tool calls (no device, no network)."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from common.autonomy.agent.action_ledger import ActionLedger  # noqa: E402


class MyToolCalls(unittest.TestCase):
    def setUp(self):
        self.box = tempfile.TemporaryDirectory()
        self.addCleanup(self.box.cleanup)
        self.dir = Path(self.box.name)
        self.config = self.dir / "noob.json"
        self.config.write_text(json.dumps({"paths": {"jobs": str(self.dir / "jobs")}}))
        self.ledger = self.dir / "action_ledger.sqlite3"

    def ask(self, request="{}"):
        run = subprocess.run([sys.executable, str(HERE / "my_tool_calls.py")], input=request, text=True,
                             capture_output=True, timeout=10, env={**os.environ, "NOOB_CONFIG": str(self.config)})
        return run.returncode, json.loads(run.stdout)

    def test_before_the_first_call_it_says_so_and_creates_nothing(self):
        code, answer = self.ask()
        self.assertEqual((code, answer["total"], answer["calls"]), (0, 0, []))
        self.assertFalse(self.ledger.exists())

    def test_newest_first_with_plain_words_and_held_events(self):
        ledger = ActionLedger(self.ledger)
        ledger.begin("j1", "a", "take_photo", {})
        ledger.finish("j1", "a", {"ok": True, "file": "moon.jpg"})
        ledger.begin("j1", "b", "speak", {"text": "hi"})
        ledger.mark_job_pending_ambiguous("j1")
        ledger.hold_events(["e7"], "j1")
        _, answer = self.ask()
        self.assertEqual([(c["tool"], c["result"]) for c in answer["calls"]],
                         [("speak", "cut off; not repeated"), ("take_photo", "done")])
        self.assertEqual(answer["held_events"][0]["event"], "e7")
        self.assertNotIn("moon", json.dumps(answer))
        _, answer = self.ask('{"tool": "take_photo", "details": true, "limit": 999}')
        self.assertEqual(answer["total"], 1)
        self.assertIn("moon", answer["calls"][0]["answer"])

    def test_the_worker_setting_wins(self):
        other = self.dir / "mine.sqlite3"
        ActionLedger(other)
        self.config.write_text(json.dumps({"agent": {"worker": {"action_ledger": str(other)}}}))
        self.assertEqual(self.ask()[1]["where"], str(other))

    def test_bad_input_is_an_error_she_can_read(self):
        for request in ("[1]", "{", '{"limit": "many"}'):
            code, answer = self.ask(request)
            self.assertEqual((code, answer["ok"]), (1, False))


if __name__ == "__main__":
    unittest.main()
