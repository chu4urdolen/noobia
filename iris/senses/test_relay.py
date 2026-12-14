import io
from contextlib import redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import os
import subprocess
import time

from relay import (ack, capture, connect, export, feed, feed_line, ingest,
                   main, neo_is_offline, parse_feed_kinds, poll_journal, sweep, sync)

NOOBIA = Path(__file__).resolve().parents[2]
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.sense import parse_line  # noqa: E402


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



class FeedTest(unittest.TestCase):
    def _kinds(self):
        return parse_feed_kinds("MIC_LOUDNESS_RISE=20,ULTRASONIC_CHANGE=20")

    def test_feed_line_matches_installed_patterns(self):
        import json as _json
        patterns = _json.loads((NOOBIA / "iris/autonomy/patterns.json").read_text())
        known = {(x["match"]["sense"], x["match"]["event"]) for x in patterns["store"]}
        for kind in ("MIC_LOUDNESS_RISE", "ULTRASONIC_CHANGE"):
            event_id = "iris-" + "a" * 32
            line = feed_line(20, kind, event_id, "2026-12-14T22:59:42Z",
                             "NRP/1 0 EVENT " + kind + " time_ms=1 older=52 newer=117")
            self.assertTrue(line.startswith("noobia-sense: "))
            parsed = parse_line(line)
            self.assertIsNotNone(parsed, line)
            self.assertEqual((parsed["sense"], parsed["event"]),
                             ("iris_esp", kind.lower()))
            self.assertIn(("iris_esp", kind.lower()), known)   # an installed pattern owns this pair
            self.assertEqual(parsed["p"], 20)
            self.assertEqual(parsed["fields"]["id"], event_id)
            self.assertIn("time_ms=1", parsed["text"])
            self.assertLessEqual(len(line.encode("utf-8")), 512)

    def test_journal_regex_only_feeds_alerts(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "neo.db")
            view = Path(tmp) / "senses.log"
            kinds = parse_feed_kinds("LOG=20")
            feed(db, view, Path(tmp) / "nope", 20, kinds, 300, 1800)
            capture(db, "neo.neod", "LOG", "periodic status healthy")
            alert_id = capture(db, "neo.neod", "LOG", "USB broker failed to reconnect")
            result = feed(db, view, Path(tmp) / "nope", 20, kinds, 300, 1800)
            self.assertEqual((result["skipped"], result["fed"]), (1, 1))
            parsed = parse_line(view.read_text())
            self.assertEqual((parsed["sense"], parsed["event"]), ("iris_neo", "log_alert"))
            self.assertEqual(parsed["fields"]["id"], alert_id)
            self.assertEqual(db.execute("SELECT sum(delivered) FROM events").fetchone()[0], 0)
            db.close()

    def test_first_run_seeds_cursor_and_skips_backlog(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "neo.db")
            view = Path(tmp) / "autonomy" / "senses.log"
            for _ in range(3):
                capture(db, "iris.esp32", "MIC_LOUDNESS_RISE",
                        "NRP/1 0 EVENT MIC_LOUDNESS_RISE time_ms=1 older=52 newer=117")
            s = feed(db, view, Path(tmp) / "nope", 20, self._kinds(), 300, 1800)
            self.assertEqual((s["rows"], s["fed"]), (0, 0))     # backlog stays history
            self.assertFalse(view.exists())
            relay_id = capture(db, "iris.esp32", "ULTRASONIC_CHANGE", "NRP/1 0 EVENT ULTRASONIC_CHANGE time_ms=2")
            s2 = feed(db, view, Path(tmp) / "nope", 20, self._kinds(), 300, 1800)
            self.assertEqual(s2["fed"], 1)
            self.assertIn(relay_id, view.read_text())
            s3 = feed(db, view, Path(tmp) / "nope", 20, self._kinds(), 300, 1800)
            self.assertEqual(s3["rows"], 0)
            db.close()

    def test_feed_never_touches_delivered_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "neo.db")
            view = Path(tmp) / "autonomy" / "senses.log"
            feed(db, view, Path(tmp) / "nope", 20, self._kinds(), 300, 1800)   # seed cursor
            relay_id = capture(db, "iris.esp32", "MIC_LOUDNESS_RISE",
                               "NRP/1 0 EVENT MIC_LOUDNESS_RISE time_ms=1 older=52 newer=117")
            s = feed(db, view, Path(tmp) / "nope", 20, self._kinds(), 300, 1800)
            self.assertEqual(s["fed"], 1)
            self.assertEqual(db.execute("SELECT sum(delivered) FROM events").fetchone()[0], 0)
            output = io.StringIO()
            with redirect_stdout(output):
                export(db, 10)                                      # Nexus sync can still pull it
            import json
            self.assertIn(relay_id, json.loads(output.getvalue())["id"])
            db.close()

    def test_cooldown_marks_second_recent(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "neo.db")
            view = Path(tmp) / "autonomy" / "senses.log"
            feed(db, view, Path(tmp) / "nope", 20, self._kinds(), 300, 1800)   # seed cursor
            capture(db, "iris.esp32", "MIC_LOUDNESS_RISE", "NRP/1 0 EVENT MIC_LOUDNESS_RISE time_ms=1 older=52 newer=117")
            capture(db, "iris.esp32", "MIC_LOUDNESS_RISE", "NRP/1 0 EVENT MIC_LOUDNESS_RISE time_ms=2 older=52 newer=120")
            s = feed(db, view, Path(tmp) / "nope", 20, self._kinds(), 300, 1800)
            self.assertEqual((s["fed"], s["recent"]), (1, 1))
            self.assertEqual(len(view.read_text().splitlines()), 1)
            self.assertEqual({r[0] for r in db.execute("SELECT DISTINCT state FROM processing")},
                             {"fed", "recent"})
            db.close()

    def test_self_speech_is_suppressed(self):
        import fcntl
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "neo.db")
            view = Path(tmp) / "autonomy" / "senses.log"
            feed(db, view, Path(tmp) / "nope", 20, self._kinds(), 300, 1800)   # seed cursor
            lock = Path(tmp) / "say.lock"
            relay_id = capture(db, "iris.esp32", "MIC_LOUDNESS_RISE",
                               "NRP/1 0 EVENT MIC_LOUDNESS_RISE time_ms=1 older=52 newer=117")
            with open(lock, "a") as fh:
                fcntl.flock(fh, fcntl.LOCK_EX)     # iris_say speaking right now
                s = feed(db, view, Path(tmp) / "nope", 20, self._kinds(), 300, 1800, say_lock=lock)
            self.assertEqual((s["fed"], s["self_speech"]), (0, 1))
            self.assertFalse(view.exists())
            # after the lock is released, the stamped finish time still covers the quiet window
            os.utime(lock, (time.time(), time.time()))
            s2 = feed(db, view, Path(tmp) / "nope", 20, self._kinds(), 300, 1800, say_lock=lock)
            self.assertEqual(s2["rows"], 0)        # cursor already advanced; never re-fed
            db.close()

    def test_stale_row_is_closed_out_not_fed(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "neo.db")
            view = Path(tmp) / "autonomy" / "senses.log"
            feed(db, view, Path(tmp) / "nope", 20, self._kinds(), 300, 1800)   # seed cursor
            db.execute("INSERT INTO events VALUES (?,?,?,?,?,0)",
                       ("iris-" + "b" * 32, "2020-01-01T00:00:00Z", "iris.esp32",
                        "MIC_LOUDNESS_RISE", "NRP/1 0 EVENT MIC_LOUDNESS_RISE x"))
            s = feed(db, view, Path(tmp) / "nope", 20, self._kinds(), 300, 1800)
            self.assertEqual((s["stale"], s["fed"]), (1, 0))
            self.assertFalse(view.exists())
            self.assertEqual(db.execute("SELECT sum(delivered) FROM events").fetchone()[0], 0)
            db.close()

    def test_kill_switch_disables_and_touches_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "neo.db")
            view = Path(tmp) / "autonomy" / "senses.log"
            kill = Path(tmp) / "disable"
            kill.write_text("off")
            relay_id = capture(db, "iris.esp32", "MIC_LOUDNESS_RISE", "NRP/1 0 EVENT MIC_LOUDNESS_RISE x")
            s = feed(db, view, kill, 20, self._kinds(), 300, 1800)
            self.assertTrue(s["disabled"])
            self.assertEqual(db.execute("SELECT delivered FROM events WHERE id=?", (relay_id,)).fetchone()[0], 0)
            self.assertFalse(view.exists())
            self.assertIsNone(db.execute("SELECT value FROM feed_state").fetchone())
            db.close()

    def test_view_write_failure_keeps_rows_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "neo.db")
            feed(db, Path(tmp) / "v", Path(tmp) / "nope", 20, self._kinds(), 300, 1800)  # seed cursor
            bad_view = Path(tmp)  # a directory: opening it for append must fail
            relay_id = capture(db, "iris.esp32", "MIC_LOUDNESS_RISE", "NRP/1 0 EVENT MIC_LOUDNESS_RISE x")
            cursor_before = db.execute("SELECT value FROM feed_state WHERE name='feed'").fetchone()[0]
            with self.assertRaises(OSError):
                feed(db, bad_view, Path(tmp) / "nope", 20, self._kinds(), 300, 1800)
            self.assertEqual(db.execute("SELECT delivered FROM events WHERE id=?", (relay_id,)).fetchone()[0], 0)
            self.assertIsNone(db.execute("SELECT id FROM processing WHERE id=?", (relay_id,)).fetchone())
            cursor_after = db.execute("SELECT value FROM feed_state WHERE name='feed'").fetchone()[0]
            self.assertEqual(cursor_before, cursor_after)   # retry on the next tick
            db.close()

    def test_sweep_advances_cursor_without_touching_delivered(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = connect(Path(tmp) / "neo.db")
            feed(db, Path(tmp) / "v", Path(tmp) / "nope", 20, self._kinds(), 300, 1800)   # seed cursor
            for _ in range(3):
                capture(db, "neo.usb", "LINK_UP", "x")
            s = sweep(db)
            self.assertEqual(s["superseded"], 3)
            self.assertEqual(db.execute("SELECT sum(delivered) FROM events").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM processing WHERE state='superseded'").fetchone()[0], 3)
            s2 = feed(db, Path(tmp) / "v", Path(tmp) / "nope", 20, self._kinds(), 300, 1800)
            self.assertEqual(s2["rows"], 0)
            db.close()

    def test_sweep_cli_requires_confirm(self):
        with tempfile.TemporaryDirectory() as tmp:
            dbpath = Path(tmp) / "neo.db"
            db = connect(dbpath)
            capture(db, "neo.usb", "LINK_UP", "x")
            db.close()
            old_argv = sys.argv
            try:
                sys.argv = ["relay.py", "--db", str(dbpath), "sweep"]
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = main()
                self.assertEqual(rc, 0)
                self.assertIn("requires --confirm", buf.getvalue())
                db = connect(dbpath)
                self.assertEqual(db.execute("SELECT sum(delivered) FROM events").fetchone()[0], 0)
                db.execute("CREATE TABLE IF NOT EXISTS feed_state (name TEXT PRIMARY KEY, value INTEGER NOT NULL)")
                self.assertIsNone(db.execute("SELECT value FROM feed_state WHERE name='feed'").fetchone())
                db.close()
            finally:
                sys.argv = old_argv

    def test_parse_feed_kinds_rejects_bad_specs(self):
        for bad in ("", "NOTIFY", "NOTIFY=100", "NO-TIFY=5", "NOTIFY=-1"):
            with self.assertRaises(ValueError):
                parse_feed_kinds(bad)
        self.assertEqual(parse_feed_kinds("NOTIFY=30,ULTRASONIC_CHANGE=20"),
                         {"NOTIFY": 30, "ULTRASONIC_CHANGE": 20})


if __name__ == "__main__":
    unittest.main()
