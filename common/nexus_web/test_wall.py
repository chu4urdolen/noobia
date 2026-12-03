"""Offline tests for the wall's data source (no SSH, no tmux)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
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
        for key in ("machines", "screens", "ledger", "people", "gpu", "messages", "council"):
            self.assertIn(key, d)
        self.assertEqual([m["name"] for m in d["machines"]], [m["name"] for m in wall.MACHINES])


if __name__ == "__main__":
    unittest.main()
