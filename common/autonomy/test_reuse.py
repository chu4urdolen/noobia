"""Offline second-Noob probe for the common autonomy stack."""

import json
from contextlib import closing
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from common.autonomy.noob import Noob
from common.autonomy.prioritizer import Prioritizer
from common.autonomy.views import ViewReader
from common.autonomy.profile import Profile
from common.autonomy.config import save_event_priorities
from common.autonomy.events import EventStore
from common.autonomy.aigel_client import AigelClient
from common.autonomy.memory.journal import JournalManager
from common.autonomy.reflex.engine import ReflexEngine
from common.autonomy import stream_logger
from common.autonomy.pattern_db import PatternDB


class ReuseTest(unittest.TestCase):
    def test_second_noob_has_own_identity_and_paths(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            cfg = root / "moth.json"
            cfg.write_text(json.dumps({
                "version": 2, "name": "moth", "home": str(root / "moth"),
                "logs": {"view": str(root / "moth.log")},
                "autonomy": {"prioritizer": {"sources": ["moth-radio"]}},
            }))
            with patch.dict(os.environ, {"NOOB_CONFIG": str(cfg)}):
                noob = Noob.load()
                self.assertEqual(noob.name, "moth")
                self.assertEqual(noob.autonomy_config()["host"], "moth")
                self.assertEqual(noob.autonomy_config()["view"]["log_file"], str(root / "moth.log"))
                self.assertEqual(noob.autonomy_config()["prioritizer"]["sources"], ["moth-radio"])
                event = EventStore(root / "events.db", boot_id="boot").capture("radio is quiet", "moth-radio")
                self.assertTrue(event.event_id.startswith("moth-boot-"))
                journal = JournalManager(root / "journal.md")
                self.assertIn("Moth Daily Journal", journal.journal_path.read_text())
                engine = ReflexEngine(root / "reflexes.db")
                rule_id = engine.add_rule("radio", "/bin/true")
                self.assertEqual(engine.list_rules()[0].author, "moth")
                self.assertEqual(rule_id, 1)
                self.assertEqual(AigelClient(endpoint_url="http://127.0.0.1:1").host_id, "moth")
                self.assertEqual(stream_logger.get_log_file(), root / "moth" / "logs" / "stream.jsonl")

    def test_legacy_aigel_endpoint_is_not_doubled(self):
        old = Noob.from_legacy({"name": "moth"}, Path("/nonexistent/moth-profile.json"),
                               autonomy_path=Path("/nonexistent/moth-autonomy.json"))
        old.config["services"]["aigel"] = "http://127.0.0.1:112/api/v1/chunk"
        self.assertEqual(old.autonomy_config()["aigel"]["url"], "http://127.0.0.1:112/api/v1/chunk")
        with patch.object(Noob, "load", return_value=old):
            self.assertEqual(AigelClient().endpoint_url, "http://127.0.0.1:112/api/v1/chunk")

    def test_shared_defaults_do_not_identify_lynx(self):
        self.assertNotIn("lynx-bluetoothd", Prioritizer().sources)
        self.assertNotIn("lynx", str(ViewReader("noobia-sense", backend="file").log_file))
        self.assertNotEqual(Profile.load("/nonexistent/noobia-moth-profile.json").name, "lynx")

    def test_one_noobs_priorities_do_not_change_shared_default(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            (folder / "event_priorities.json").write_text('{"version":1,"events":[]}\n')
            before = (folder / "event_priorities.json").read_bytes()
            save_event_priorities("lynx", {"version": 1, "events": [{"sense": "touch", "event": "hold", "priority": 5}]}, folder)
            self.assertEqual((folder / "event_priorities.json").read_bytes(), before)

    def test_seeded_patterns_stay_with_their_host(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "patterns.db"
            PatternDB(path, seed_defaults=True, seed_host="lynx")
            db = PatternDB(path, seed_defaults=True, seed_host="moth")
            with closing(db._connect()) as conn:
                rows = conn.execute("SELECT pattern_id, host FROM patterns WHERE origin = 'default'").fetchall()
            self.assertEqual({row["host"] for row in rows}, {"lynx", "moth"})
            self.assertEqual(len({row["pattern_id"] for row in rows}), 6)


if __name__ == "__main__":
    unittest.main()
