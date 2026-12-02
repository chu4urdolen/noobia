"""Tests for the memory boot sequence (section 7.3) from a profile, on a temp folder."""

import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from common.autonomy.memory import boot, consolidate  # noqa: E402
from common.autonomy.memory.notes import NotesDB  # noqa: E402
from common.autonomy.memory.test_consolidate import FakeMind, ts  # noqa: E402


class BootTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        NotesDB(self.root / "notes.db")
        (self.root / "AGENTS.md").write_text("# Lynx\nI am kind and curious.\n")
        self.profile = {"name": "lynx", "timezone": "Europe/Sofia",
                        "memory": {"notes_db": str(self.root / "notes.db"), "agents_md": str(self.root / "AGENTS.md"),
                                   "seed": "I am Lynx.", "brain": str(self.root / "brain.json")}}

    def tearDown(self):
        self.folder.cleanup()

    def add(self, nid, day, text):
        con = sqlite3.connect(self.root / "notes.db")
        with con:
            con.execute("insert into notes (id, ts, text, tags, processed) values (?, ?, ?, '', 0)", (nid, ts(day), text))

    def test_full_sequence_from_the_profile(self):
        self.add("a", "2026-11-27", "Banshee woke me up.")
        self.add("b", "2026-11-28", "I found 24 networks.")
        self.add("c", "2026-12-02", "Today.")
        result = boot.run(self.profile, infer_fn=FakeMind(), today="2026-12-02")
        self.assertEqual([d["day"] for d in result["consolidation"]["consolidated"]], ["2026-11-27", "2026-11-28"])
        effective = (self.root / "EFFECTIVE_AGENT.md").read_text()
        self.assertTrue(effective.startswith("# Lynx\nI am kind and curious."))
        self.assertIn("## Life so far\nI am Lynx.", effective)
        self.assertIn("## Yesterday (2026-11-28)\nI lived a day: I found 24 networks.", effective)
        self.assertEqual((self.root / "AGENTS.md").read_text(), "# Lynx\nI am kind and curious.\n")  # permanent
        outbox = sorted(p.name for p in (self.root / "argus-outbox").iterdir())
        self.assertEqual(outbox, ["lifestory-lynx-2026-11-27.json", "lifestory-lynx-2026-11-28.json"])
        archived = json.loads((self.root / "argus-outbox" / outbox[0]).read_text())
        self.assertEqual([n["id"] for n in archived["notes"]], ["a"])
        raw = (self.root / "argus-outbox" / outbox[0]).read_text()
        self.assertNotIn("I am kind and curious", raw)  # Argus gets the life story, never AGENTS.md
        self.assertEqual(set(archived), {"noob", "day", "archived_for", "created_at", "life_so_far", "yesterday", "notes"})
        again = boot.run(self.profile, infer_fn=FakeMind(), today="2026-12-02")  # a second boot the same day
        self.assertEqual(again["consolidation"]["consolidated"], [])
        self.assertEqual(again["argus_outbox"], [])

    def test_offline_boot_keeps_notes_and_still_builds_the_description(self):
        self.add("a", "2026-11-27", "Banshee woke me up.")

        def down(prompt, context_size):
            raise OSError("Nexus unreachable")
        result = boot.run(self.profile, infer_fn=down, today="2026-12-02")
        self.assertIn("inference unavailable", result["consolidation"]["skipped"])
        self.assertIn("## Life so far\nI am Lynx.", (self.root / "EFFECTIVE_AGENT.md").read_text())
        con = sqlite3.connect(self.root / "notes.db")
        self.assertEqual(con.execute("select processed from notes").fetchone()[0], 0)

    def test_dry_run_writes_nothing(self):
        self.add("a", "2026-11-27", "Banshee woke me up.")
        boot.run(self.profile, infer_fn=FakeMind(), today="2026-12-02", dry_run=True)
        written = sorted(p.name for p in self.root.iterdir() if not p.name.endswith(("-wal", "-shm")))
        self.assertEqual(written, ["AGENTS.md", "notes.db"])  # SQLite WAL sidecars aside

    def test_personal_notes_never_go_to_a_cloud_backend(self):
        brain = self.root / "brain.json"
        brain.write_text(json.dumps({"backends": [{"name": "cloud", "tier": "cloud", "base_url": "https://x/v1"}]}))
        self.assertIsNone(boot.brain_infer(str(brain)))
        brain.write_text(json.dumps({"backends": [
            {"name": "cloud", "tier": "cloud", "base_url": "https://x/v1"},
            {"name": "nexus-qwen", "tier": "nexus", "base_url": "http://127.0.0.1:9/v1"}]}))
        infer = boot.brain_infer(str(brain))
        with self.assertRaises(OSError) as caught:
            infer("hello", 100)
        self.assertIn("nexus-qwen", str(caught.exception))
        self.assertNotIn("cloud", str(caught.exception))

    def test_defaults_come_from_the_notes_folder(self):
        cfg = boot.memory_config({"name": "iris", "memory": {"notes_db": "/var/lib/noobia/memory/notes.db"}})
        self.assertEqual((cfg["name"], cfg["life_story"], cfg["effective"]),
                         ("Iris", "/var/lib/noobia/memory/lifestory.json", "/var/lib/noobia/memory/EFFECTIVE_AGENT.md"))
        with self.assertRaises(ValueError):
            boot.memory_config({"name": "x"})


class OneDatabaseTest(unittest.TestCase):
    """A version-2 config: everything from the one loader, memory in memory.db."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.home = Path(self.folder.name)
        (self.home / "AGENTS.md").write_text("# Lynx\nI am kind.\n")
        self.profile = {"version": 2, "name": "lynx", "home": str(self.home), "agents_md": str(self.home / "AGENTS.md"),
                        "memory": {"seed": "I am Lynx."}, "services": {"brain": ["local:9/v1"]}}
        from common.autonomy.memory.store import MemoryStore
        self.store = MemoryStore(self.home / "memory" / "memory.db")

    def tearDown(self):
        self.folder.cleanup()

    def test_full_sequence_on_memory_db(self):
        self.store.add_note("Banshee woke me up.", note_id="a", ts=ts("2026-11-27"))
        self.store.add_note("I found 24 networks.", note_id="b", ts=ts("2026-11-28"))
        self.store.add_note("Today.", note_id="c", ts=ts("2026-12-02"))
        cfg = boot.memory_config(self.profile)
        self.assertEqual(cfg["memory_db"], str(self.home / "memory" / "memory.db"))
        self.assertEqual([b["tier"] for b in cfg["brain"]], ["local"])
        result = boot.run(self.profile, infer_fn=FakeMind(), today="2026-12-02")
        self.assertEqual([d["day"] for d in result["consolidation"]["consolidated"]], ["2026-11-27", "2026-11-28"])
        story = self.store.life_story()
        self.assertEqual(story["last_checkpoint_day"], "2026-11-28")
        self.assertEqual([n["id"] for n in self.store.notes(pending_only=True)], ["c"])
        effective = (self.home / "memory" / "EFFECTIVE_AGENT.md").read_text()
        self.assertIn("## Yesterday (2026-11-28)", effective)
        self.assertEqual(len(list((self.home / "memory" / "argus-outbox").iterdir())), 2)

    def test_late_notes_keep_the_checkpoint(self):
        self.store.add_note("Day one.", note_id="a", ts=ts("2026-11-27"))
        self.store.add_note("Day two.", note_id="b", ts=ts("2026-11-28"))
        boot.run(self.profile, infer_fn=FakeMind(), today="2026-11-30")
        self.store.add_note("Remembered later.", note_id="late", ts=ts("2026-11-27", "20:00"))
        consolidate.consolidate(consolidate.DbStore(self.store.path), "Lynx", "I am Lynx.", today="2026-11-30",
                                reconcile_late=True, infer_fn=FakeMind(), log=lambda *a: None)
        story = self.store.life_story()
        self.assertEqual(story["last_checkpoint_day"], "2026-11-28")
        self.assertEqual((story["history"][-1]["day"], story["history"][-1]["late"]), ("2026-11-27", True))
        self.assertIn("- 2026-11-27 (late notes):", story["life_so_far"])


class FollowTest(unittest.TestCase):
    def test_rollover_is_just_after_local_midnight(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("Europe/Sofia")
        self.assertEqual(boot.seconds_to_rollover(datetime(2026, 12, 2, 23, 0, tzinfo=tz)), 3600 + 300)
        self.assertEqual(boot.seconds_to_rollover(datetime(2026, 12, 2, 23, 59, 59, tzinfo=tz)), 1 + 300)

    def test_follow_retries_in_30_min_when_nexus_did_not_answer(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            NotesDB(root / "notes.db")
            con = sqlite3.connect(root / "notes.db")
            with con:
                con.execute("insert into notes (id, ts, text, tags, processed) values ('a', ?, 'x', '', 0)",
                            (ts("2026-11-27"),))
            brain = root / "brain.json"
            brain.write_text(json.dumps({"backends": [{"name": "nexus-qwen", "tier": "nexus",
                                                       "base_url": "http://127.0.0.1:9/v1"}]}))
            profile = root / "noob.json"
            profile.write_text(json.dumps({"name": "lynx", "memory": {"notes_db": str(root / "notes.db"),
                                                                      "brain": str(brain)}}))
            sleeps = []
            from datetime import datetime
            from zoneinfo import ZoneInfo
            boot.follow(str(profile), sleep=sleeps.append, rounds=2,
                        clock=lambda: datetime(2026, 12, 2, 10, 0, tzinfo=ZoneInfo("Europe/Sofia")))
            self.assertEqual(sleeps, [boot.RETRY_S])

    def test_memory_calls_wait_generously(self):
        self.assertGreaterEqual(boot.MEMORY_TIMEOUT_S, 600)

    def test_follow_runs_at_start_and_survives_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            sleeps = []
            boot.follow(str(Path(folder) / "missing.json"), sleep=sleeps.append, rounds=2)
            self.assertEqual(len(sleeps), 1)  # ran, failed honestly, slept to rollover, ran again


if __name__ == "__main__":
    unittest.main()
