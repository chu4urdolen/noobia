#!/usr/bin/env python3
"""Offline: iris-journal-v1 installs, works through her agent's catalogue, and rolls back."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import build_harness_packet  # noqa: E402
import build_journal_packet  # noqa: E402

APPLY = REPO / "common/tools/packet_apply.py"
DEST = build_journal_packet.DEST


class JournalPacketTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # A fake Neo: the harness as built, without the journal tool (as installed today).
        self.root = self.tmp / "root"
        shutil.copytree(build_harness_packet.build(self.tmp / "harness"), self.root)
        (self.root / DEST).unlink()
        self.home = self.root / "home/iris"
        self.app = self.home / "iris-noobia"
        cfg = self.app / "noob.json"
        text = cfg.read_text().replace("/home/iris", str(self.home))
        cfg.write_text(text.replace("/var/lib/noobia", str(self.root / "var/lib/noobia")))
        self.db = self.app / "memory/journal.sqlite3"
        self.stage = build_journal_packet.build(self.tmp / "stage")

    def apply(self, *args):
        proc = subprocess.run([sys.executable, str(APPLY), "--state", str(self.tmp / "state"), *map(str, args),
                               "--root", str(self.root)], capture_output=True, text=True, timeout=30)
        return json.loads(proc.stdout)

    def install(self):
        return self.apply("install", self.stage / "MANIFEST.json", "--from", self.stage)

    def agent(self, code):
        """Run code against her agent's Catalog with the worker unit's environment."""
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "NOOBIA": str(self.tmp / "absent"),
               "NOOB_CONFIG": str(self.app / "noob.json"),
               "NOOBIA_CONTACT_BOOK": str(self.app / "CONTACT-BOOK.md"),
               "PYTHONPATH": f"{self.home}/noobia/autonomy/agent:{self.home}/noobia:{self.home}/noobia/autonomy"}
        proc = subprocess.run([sys.executable, "-c", "import agent, json\nc = agent.Catalog()\n" + code], env=env,
                              cwd=self.app, capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def journal(self, **request):
        answer = self.agent(f"print(json.dumps(c.run('journal', {request!r})))")
        self.assertTrue(answer["ok"], answer)
        return answer

    def test_install_use_and_rollback_keeps_her_entries(self):
        self.assertNotIn("journal", self.agent("print(json.dumps(sorted(c.entries())))"))
        self.assertEqual(self.install()["files"], {DEST: "created"})
        self.assertEqual(os.stat(self.root / DEST).st_mode & 0o777, 0o755)
        self.assertIn("journal", self.agent("print(json.dumps(sorted(c.entries())))"))

        # The packet's read-only live check: before her first entry there is no database, so
        # reading answers with this error and creates nothing.
        empty = self.agent("print(json.dumps(c.run('journal', {'action': 'days'})))")
        self.assertIn("unable to open database file", json.dumps(empty))
        self.assertFalse(self.db.exists(), "reading must not create her journal")

        self.journal(action="add", text="rehearsal only")
        self.assertIn("rehearsal only", json.dumps(self.journal(action="list")))
        self.assertEqual(os.stat(self.db).st_mode & 0o777, 0o600)

        before = self.db.read_bytes()
        self.assertEqual(self.apply("rollback", "iris-journal-v1")["files"], {DEST: "removed"})
        self.assertNotIn("journal", self.agent("print(json.dumps(sorted(c.entries())))"))
        self.assertEqual(self.db.read_bytes(), before)

    def test_harness_build_retains_the_same_tool(self):
        stage = build_harness_packet.build(self.tmp / "again")
        listed = {f["path"]: f for f in json.loads((stage / "MANIFEST.json").read_text())["files"]}
        one = json.loads((self.stage / "MANIFEST.json").read_text())["files"][0]
        self.assertEqual(listed[DEST], one)
        self.assertEqual(hashlib.sha256((stage / DEST).read_bytes()).hexdigest(), one["sha256"])


if __name__ == "__main__":
    unittest.main()
