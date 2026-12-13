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
            with mock.patch.object(ib, "_said", return_value=[]):
                self.assertEqual(ib.history()["turns"], [{"ts": 2, "message": "how are you?", "reply": "Well."}])

    def test_history_shows_her_replies_and_her_forge_say_messages(self):
        conv = {"turns": [{"ts": 10, "prompt": "CHAT: Banshee: hi there", "reply": "Hello Banshee."},
                          {"ts": 20, "prompt": "SENSE: light went dim", "reply": "It got dark."},
                          {"ts": 30, "prompt": f"CHAT: {ib.SENDER}: yo", "reply": "Hi Tom."}]}
        said = [{"kind": "forge_say", "ts": 11, "to": "Banshee", "text": "Hello Banshee."},
                {"kind": "forge_say", "ts": 25, "to": "Lynx", "text": "Hi Lynx!"}]
        with mock.patch.object(ib.forge_talk, "_run", return_value=done(json.dumps(conv))), \
             mock.patch.object(ib, "_said", return_value=said):
            items = ib.history()["items"]
        self.assertEqual([i["kind"] for i in items], ["reply", "reply", "forge_say", "page"])
        self.assertEqual(items[0]["from"], "Banshee")
        self.assertEqual(items[0]["sent_to"], "Banshee")        # her reply routed back is not shown twice
        self.assertEqual(items[1]["from"], "her senses")
        self.assertEqual(items[2]["to"], "Lynx")

    def test_said_reads_iris_messages_from_forge_talk(self):
        import sqlite3, tempfile
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "t.db"
            c = sqlite3.connect(db)
            c.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, at TEXT, sender TEXT, target TEXT, text TEXT)")
            c.execute("INSERT INTO messages (at, sender, target, text) VALUES "
                      "('2026-12-13T17:07:51+00:00','Iris','Lynx','Iris: Hi Lynx!'),"
                      "('2026-12-13T17:08:00+00:00','Lynx','Iris','Lynx: hi')")
            c.commit(); c.close()
            with mock.patch.object(ib.forge_talk, "TALK_DB", db):
                said = ib._said(10)
        self.assertEqual(len(said), 1)
        self.assertEqual((said[0]["to"], said[0]["text"]), ("Lynx", "Hi Lynx!"))

    def test_history_restores_replies_her_memory_clipped(self):
        conv = {"turns": [{"ts": 5, "prompt": f"CHAT: {ib.SENDER}: tell me", "reply": "Here is the start of a long"}]}
        jobs = json.dumps({"ok": True, "text": "Here is the start of a long answer that her memory cut short."})
        out = json.dumps(conv) + "\n" + ib.MARK + "\n" + jobs + "\n"
        with mock.patch.object(ib.forge_talk, "_run", return_value=done(out)), \
             mock.patch.object(ib, "_said", return_value=[]):
            self.assertEqual(ib.history()["turns"][0]["reply"],
                             "Here is the start of a long answer that her memory cut short.")

    def test_ssh_failure_is_iris_unavailable(self):
        with mock.patch.object(ib.forge_talk, "_run", return_value=done("", 255)):
            with self.assertRaises(ib.IrisUnavailable):
                ib.history()


if __name__ == "__main__":
    unittest.main()
