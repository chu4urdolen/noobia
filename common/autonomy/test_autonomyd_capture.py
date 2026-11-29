"""autonomyd: capture before the view position is saved; opt-in events.db retention.

Gwyn, 2026-11-29, from Dushich's audits for Rose (capture-before-cursor;
events.db grows without bound; capture errors were swallowed).
"""
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ.setdefault("NOOBIA_VIEWS_SINK", "null")

import agent_link  # noqa: E402
import autonomyd  # noqa: E402
import events  # noqa: E402


class Sink(agent_link.Adapter):
    def __init__(self, state_dir, **kw):
        super().__init__(state_dir, **kw)
        self.sent = []

    def _send(self, message):
        self.sent.append(message)


class Reader:
    """Records the order of reads and saves, like views.ViewReader with defer_save."""

    def __init__(self, lines, journal):
        self.lines, self.journal = list(lines), journal

    def read_new(self):
        out, self.lines = self.lines, []
        self.journal.append(("read", len(out)))
        if not getattr(self, "defer_save", False):
            self.journal.append(("save", None))
        return out

    def save_state(self):
        self.journal.append(("save", None))


class Store(events.EventStore):
    def __init__(self, *a, journal=None, fail=False, **kw):
        super().__init__(*a, **kw)
        self.journal, self.fail = journal, fail

    def capture(self, raw_text, origin, **kw):
        if self.fail:
            raise OSError("disk full")
        self.journal.append(("capture", raw_text))
        return super().capture(raw_text, origin, **kw)


def config(d, **events_cfg):
    return {"host": "rose", "view": {"backend": "file", "log_file": str(d / "x")},
            "aigel": {"url": "http://127.0.0.1:9/none", "enabled": False},
            "adapter": {"spec": "x:y", "state_dir": str(d / "a")},
            "events": {"db_path": str(d / "events.db"), **events_cfg},
            "ranker": {"store_file": str(d / "patterns.json")},
            "prioritizer": {"enabled": False},
            "kill_switch": str(d / "off")}


class CaptureOrderTests(unittest.TestCase):
    def make(self, d, lines, journal, fail=False, **events_cfg):
        logs = []
        daemon = autonomyd.Daemon(config(d, **events_cfg), reader=Reader(lines, journal),
                                  adapter=Sink(d / "a", kill_switch=d / "off", log=logs.append),
                                  emit=lambda *a, **k: None, log=logs.append)
        daemon.event_store = Store(d / "events.db", noob_name="rose", journal=journal, fail=fail)
        return daemon, logs

    def test_lines_are_captured_before_the_position_is_saved(self):
        with tempfile.TemporaryDirectory() as td:
            journal = []
            daemon, _ = self.make(Path(td), ["NOOBIA P3 usb device.attached device=a"], journal)
            daemon.step()
            self.assertEqual(journal, [("read", 1), ("capture", "NOOBIA P3 usb device.attached device=a"),
                                       ("save", None)])

    def test_capture_failure_is_logged_not_swallowed(self):
        with tempfile.TemporaryDirectory() as td:
            daemon, logs = self.make(Path(td), ["NOOBIA P3 usb device.attached device=a"], [], fail=True)
            daemon.step()
            self.assertTrue(any("capture failed for 1/1" in line for line in logs), logs)


class RetentionTests(unittest.TestCase):
    def test_prune_removes_only_old_events(self):
        with tempfile.TemporaryDirectory() as td:
            store = events.EventStore(Path(td) / "e.db", noob_name="rose")
            store.capture("old", "rose")
            store.capture("new", "rose")
            with sqlite3.connect(Path(td) / "e.db") as conn:
                conn.execute("UPDATE events SET created_at = ? WHERE raw_text = 'old'", (time.time() - 40 * 86400,))
            self.assertEqual(store.prune(time.time() - 30 * 86400), 1)
            self.assertEqual(store.count_by_state(), {"captured": 1})

    def daemon(self, d, **events_cfg):
        return autonomyd.Daemon(config(d, **events_cfg), reader=Reader([], []),
                                adapter=Sink(d / "a", kill_switch=d / "off", log=lambda l: None),
                                emit=lambda *a, **k: None, log=lambda l: None)

    def age_one(self, d):
        daemon_store = events.EventStore(d / "events.db", noob_name="rose")
        daemon_store.capture("ancient", "rose")
        with sqlite3.connect(d / "events.db") as conn:
            conn.execute("UPDATE events SET created_at = ?", (time.time() - 90 * 86400,))

    def test_retention_is_opt_in(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            self.age_one(d)
            daemon = self.daemon(d)                     # no retain_days: Lynx's behaviour
            daemon.step()
            self.assertEqual(daemon.event_store.count_by_state(), {"captured": 1})

    def test_retention_prunes_at_most_hourly(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            self.age_one(d)
            daemon = self.daemon(d, retain_days=30)
            daemon.step()
            self.assertEqual(daemon.event_store.count_by_state(), {})
            self.age_one(d)
            daemon.step()                               # within the hour: not again
            self.assertEqual(daemon.event_store.count_by_state(), {"captured": 1})


class ViewReaderDeferTests(unittest.TestCase):
    def test_view_reader_defers_save_when_asked(self):
        import views
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "messages"
            log.write_text("")
            state = Path(td) / "state.json"
            r = views.ViewReader("noobia-sense", backend="file", log_file=log, state_file=state)
            r.defer_save = True
            r.read_new()
            self.assertFalse(state.exists())
            r.save_state()
            self.assertTrue(state.exists())


if __name__ == "__main__":
    unittest.main()
