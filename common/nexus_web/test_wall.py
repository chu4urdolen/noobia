"""Offline tests for the wall's data source (no SSH, no tmux)."""

import sys
import sqlite3
import tempfile
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import presence  # noqa: E402
import wall  # noqa: E402


class Wall(unittest.TestCase):
    def setUp(self):
        self.w = wall.Wall()

    def test_git_lists_recent_commits_with_files(self):
        g = self.w.git()
        self.assertIn("commits", g)
        for c in g["commits"]:
            self.assertRegex(c["hash"], r"^[0-9a-f]{7,}$")

    def test_git_file_only_serves_files_of_recent_commits(self):
        with self.assertRaises(ValueError):
            self.w.git_file("zz", "README.md")
        commits = [c for c in self.w.git()["commits"] if c["files"]]
        if not commits:
            self.skipTest("no recent commits with files")
        c = commits[0]
        with self.assertRaises(ValueError):
            self.w.git_file(c["hash"], "../../etc/passwd")
        f = self.w.git_file(c["hash"], c["files"][0]["path"])
        self.assertEqual(f["path"], c["files"][0]["path"])

    def test_only_local_tmux_panes_are_captured(self):
        self.assertIsNone(self.w.capture_pane({}))
        self.assertIsNone(self.w.capture_pane({"pane": "%1", "route": "lynx"}))
        self.assertIsNone(self.w.capture_pane({"pane": "%1", "route": "tmux", "host": "Argus Pi"}))

    def test_bundle_has_every_panel(self):
        d = self.w.current()
        for key in ("machines", "screens", "memories", "people", "gpu", "messages", "council"):
            self.assertIn(key, d)
        self.assertEqual([m["name"] for m in d["machines"]], [m["name"] for m in wall.MACHINES])

    def test_the_screen_notices_a_new_page_and_shows_every_noob_machine(self):
        self.assertIsInstance(self.w.current()["page"], int)
        self.assertEqual([m["name"] for m in wall.MACHINES], ["Nexus", "Argus Pi", "Lynx", "Iris"])

    def test_the_talk_panel_leaves_out_what_iris_wrote(self):          # her "not now", 2026-12-18
        with tempfile.TemporaryDirectory() as box:
            db = sqlite3.connect(Path(box) / "forge-talk.db")
            db.execute("CREATE TABLE messages(id INTEGER, at TEXT, sender TEXT, target TEXT, status TEXT, text TEXT)")
            db.executemany("INSERT INTO messages VALUES(?,'t',?,?,'delivered',?)",
                           [(1, "Iris", "Gwyn", "mine"), (2, "Gwyn", "Iris", "hello"), (3, "Aria", "Gwyn", "to all")])
            db.commit()
            db.close()
            yes = Path(box) / "yes"
            with mock.patch.object(wall, "STATE", Path(box)), mock.patch.object(wall, "IRIS_WORDS_YES", yes):
                self.assertEqual([m["text"] for m in wall.Wall.talk()["messages"]], ["to all"])
                yes.touch()
                self.assertEqual([m["text"] for m in wall.Wall.talk()["messages"]], ["mine", "hello", "to all"])

    def test_a_noob_without_an_address_is_seen_through_forge_talk(self):
        with tempfile.TemporaryDirectory() as box:
            file = Path(box) / "p.json"
            self.assertIsNone(presence.forge_state("Iris", file))
            file.write_text('{"noobs": {"iris": {"online": true}, "bee": {"online": false}}}')
            self.assertEqual(presence.forge_state("Iris", file)["state"], "online")
            self.assertEqual(presence.forge_state("Bee", file)["state"], "offline")
            self.assertIsNone(presence.forge_state("Lolth", file))

    def test_iris_is_shown_awake_or_not(self):
        off = wall.iris_screen({"online": False, "since": "2026-12-18T10:45:00+00:00", "detail": "ssh: refused"}, None)
        self.assertIn("not reachable since", off["text"])
        self.assertNotIn("ssh", off["text"])
        self.assertEqual(wall.iris_screen({"online": True}, [])["text"], "Iris is awake.")
        self.assertIn("no status", wall.iris_screen({}, None)["text"])

    def test_iris_screen_never_shows_what_others_wrote_to_her(self):
        s = wall.iris_screen({"online": True}, [
            {"kind": "reply", "ts": 1, "from": "Tom", "prompt": "a secret", "reply": "Hello"},
            {"kind": "page", "ts": 2, "message": "another secret", "reply": "Yes"},
            {"kind": "forge_say", "ts": 3, "to": "Gwyn", "text": "Good night"}])
        self.assertEqual(s["kind"], "words")
        self.assertNotIn("secret", s["text"])
        for said in ("Iris: Hello", "Iris: Yes", "Iris: Good night"):
            self.assertIn(said, s["text"])

    def test_memory_excerpts_exclude_evidence_and_private_rows(self):
        rows = [{"date": "2026-12-05", "title": "Lynx online", "wall_visible": 1,
                 "body": "# Lynx online\n\nA conversation from the night.\n\n## Evidence\nPrivate citation"},
                {"date": "2026-12-06", "title": "Private", "wall_visible": 0,
                 "body": "Personal thought"}]
        self.assertEqual(wall.memory_excerpts(rows),
                         [{"date": "2026-12-05", "title": "Lynx online",
                           "text": "A conversation from the night."}])


if __name__ == "__main__":
    unittest.main()
