"""iris_bridge: page chat with Iris, SSH and delivery faked."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import iris_bridge as ib  # noqa: E402

JOB = "a" * 32


def done(stdout, code=0):
    return subprocess.CompletedProcess([], code, stdout=stdout, stderr="boom" if code else "")


class IrisBridgeTest(unittest.TestCase):
    def test_send_delivers_as_tom_on_the_page_and_returns_the_job(self):
        with mock.patch.object(ib.forge_talk, "deliver_iris", return_value=f"queued on Iris's chat channel (Neo) as job {JOB}") as d:
            self.assertEqual(ib.send("  hello  "), {"job": JOB})
        d.assert_called_once_with(ib.SENDER, "hello")
        self.assertTrue(ib.SENDER.startswith("Tom"))

    def test_send_refuses_empty_and_long(self):
        for bad in ("   ", "x" * 1501):
            with self.assertRaises(ValueError):
                ib.send(bad)

    def test_job_pending_done_and_bad_id(self):
        with mock.patch.object(ib.forge_talk, "_run", return_value=done("PENDING\n")):
            self.assertEqual(ib.job(JOB), {"job": JOB, "done": False})
        with mock.patch.object(ib.forge_talk, "_run", return_value=done(json.dumps({"ok": True, "text": "Hi Tom.\n"}))):
            self.assertEqual(ib.job(JOB), {"job": JOB, "done": True, "ok": True, "text": "Hi Tom."})
        with self.assertRaises(ValueError):
            ib.job("../../etc/passwd")

    def test_history_keeps_only_page_turns(self):
        conv = {"turns": [{"ts": 1, "prompt": "CHAT: Gwyn: hi", "reply": "x"},
                          {"ts": 2, "prompt": f"CHAT: {ib.SENDER}: how are you?", "reply": "Well."}]}
        with mock.patch.object(ib.forge_talk, "_run", return_value=done(json.dumps(conv))):
            self.assertEqual(ib.history(), {"turns": [{"ts": 2, "message": "how are you?", "reply": "Well."}]})

    def test_ssh_failure_is_iris_unavailable(self):
        with mock.patch.object(ib.forge_talk, "_run", return_value=done("", 255)):
            with self.assertRaises(ib.IrisUnavailable):
                ib.history()


if __name__ == "__main__":
    unittest.main()
