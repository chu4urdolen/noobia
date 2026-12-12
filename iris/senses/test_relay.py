import io
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import subprocess

from relay import ack, capture, connect, export, ingest, neo_is_offline, poll_journal, sync


class RelayTest(unittest.TestCase):
    def test_sync_uses_pinned_reverse_tunnel_for_export_and_ack(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "nexus.db")
            event_id = "iris-" + "a" * 32
            row = {"id": event_id, "utc": "2026-12-12T20:00:00Z",
                   "source": "iris.esp32", "kind": "LIGHT_CHANGED",
                   "raw": "NRP/1 0 EVENT LIGHT_CHANGED value=3"}
            export_result = subprocess.CompletedProcess([], 0, stdout=json.dumps(row) + "\n")
            ack_result = subprocess.CompletedProcess([], 0, stdout="")
            with patch("relay.subprocess.run", side_effect=[export_result, ack_result]) as run:
                self.assertEqual(sync(db, "iris@127.0.0.1", "/tmp/key",
                                      "/home/iris/iris-senses-relay.py",
                                      "/home/iris/iris-senses.sqlite3", 100,
                                      port=2222, host_key_alias="10.42.77.28"), 1)
            self.assertEqual(run.call_count, 2)
            for call in run.call_args_list:
                argv = call.args[0]
                self.assertIn("-p", argv)
                self.assertEqual(argv[argv.index("-p") + 1], "2222")
                self.assertIn("HostKeyAlias=10.42.77.28", argv)
                self.assertIn("iris@127.0.0.1", argv)
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 1)
            db.close()

    def test_replay_ack_and_raw_preservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            neo = connect(Path(tmp) / "neo.db")
            nexus = connect(Path(tmp) / "nexus.db")
            raw = "NRP/1 0 EVENT LIGHT_CHANGED value=3"
            event_id = capture(neo, "iris.esp32", "LIGHT_CHANGED", raw)
            output = io.StringIO()
            with redirect_stdout(output):
                export(neo, 10)
            import json
            rows = [json.loads(output.getvalue())]
            self.assertEqual(rows[0]["id"], event_id)
            self.assertEqual(ingest(nexus, rows), [event_id])
            ingest(nexus, rows)  # lost SSH ack: replay must not duplicate
            self.assertEqual(nexus.execute("SELECT count(*) FROM events").fetchone()[0], 1)
            self.assertEqual(nexus.execute("SELECT raw FROM events").fetchone()[0], raw)
            ack(neo, [event_id])
            output = io.StringIO()
            with redirect_stdout(output):
                export(neo, 10)
            self.assertEqual(output.getvalue(), "")
            neo.close()
            nexus.close()

    def test_only_an_unreachable_neo_counts_as_offline(self):
        def failed(code, stderr):
            return subprocess.CalledProcessError(code, ["ssh"], stderr=stderr)
        self.assertTrue(neo_is_offline(failed(255, "ssh: connect to host 10.42.77.28 port 22: Connection timed out")))
        self.assertTrue(neo_is_offline(failed(255, "ssh: connect to host x port 22: No route to host")))
        self.assertFalse(neo_is_offline(failed(255, "noob@x: Permission denied (publickey).")))
        self.assertFalse(neo_is_offline(failed(255, "Host key verification failed.")))
        self.assertFalse(neo_is_offline(failed(1, "Connection refused")))
        self.assertFalse(neo_is_offline(ValueError("bad event envelope")))

    def test_bad_envelope_rolls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "events.db")
            with self.assertRaises(ValueError):
                ingest(db, [{"id": "iris-" + "a" * 32, "utc": "now",
                             "source": "test", "kind": "ok", "raw": "x"},
                            {"id": "other", "utc": "now", "source": "test",
                             "kind": "bad", "raw": "y"}])
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 0)
            db.close()

    def test_journal_cursor_survives_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.db"
            db = connect(path)
            class Result:
                stdout = '{"__CURSOR":"cursor-1","MESSAGE":"hello","_TRANSPORT":"kernel"}\n'
            with patch("relay.subprocess.run", return_value=Result()) as run:
                self.assertEqual(poll_journal(db), 1)
                self.assertIn("--since", run.call_args.args[0])
            db.close()
            db = connect(path)
            class Empty:
                stdout = ""
            with patch("relay.subprocess.run", return_value=Empty()) as run:
                self.assertEqual(poll_journal(db), 0)
                self.assertIn("cursor-1", run.call_args.args[0])
                self.assertIn("+100", run.call_args.args[0])
            db.close()

    def test_unrelated_journal_entry_is_not_copied(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "events.db")
            class Result:
                stdout = '{"__CURSOR":"cursor-private","MESSAGE":"private text","SYSLOG_IDENTIFIER":"unrelated"}\n'
            with patch("relay.subprocess.run", return_value=Result()):
                self.assertEqual(poll_journal(db), 0)
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT value FROM meta").fetchone()[0], "cursor-private")
            db.close()


if __name__ == "__main__":
    unittest.main()
