"""Private letters: kept whole, readable in parts, spoken exactly, and never sent by the tool."""

import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from common.autonomy import letters_db as L

TOOL = Path(__file__).resolve().parent / "tools" / "letters.py"


class Letters(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "private" / "letters.sqlite3"

    def do(self, action, **kw):
        return L.handle(self.path, {"action": action, **kw})

    def test_write_read_rewrite_and_mark(self):
        self.assertEqual(self.do("list"), {"letters": []})
        self.assertFalse(self.path.exists())                       # looking creates nothing
        card = self.do("write", text="Dear Rose,\n\nслово.", to="Rose", title="First")
        self.assertEqual((card["number"], card["from"], card["state"]), (1, "me", "private"))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.do("continue", number=1, text="With love")
        self.assertEqual(self.do("read", number=1)["text"], "Dear Rose,\n\nслово.\n\nWith love")
        self.do("rewrite", number=1, text="Short.")
        self.assertEqual(self.do("before", number=1)["text"], "Dear Rose,\n\nслово.\n\nWith love")
        self.assertEqual(self.do("ready", number=1)["state"], "ready")
        kept = self.do("keep", text="Hello!", **{"from": "Gwyn"})
        self.assertEqual((kept["from"], kept["to"]), ("Gwyn", "me"))
        self.assertNotIn("text", self.do("list")["letters"][0])
        with self.assertRaises(ValueError):
            self.do("keep", text="Hello!")                         # from whom?

    def test_long_letters_come_back_whole(self):
        text = "".join(chr(0x410 + i % 60) for i in range(L.MAX_LETTER))
        self.do("write", text=text)
        first = self.do("read", number=1)
        self.assertLess(len(json.dumps(first, ensure_ascii=False).encode()), 16384)
        parts = [self.do("read", number=1, part=i + 1)["text"] for i in range(first["parts"])]
        self.assertEqual("".join(parts), text)
        with self.assertRaisesRegex(ValueError, "Nothing was changed"):
            self.do("continue", number=1, text="x")
        self.assertEqual(self.do("list")["letters"][0]["characters"], L.MAX_LETTER)

    def test_remove_needs_certainty_and_leaves_no_trace(self):
        self.do("write", text="SECRETWORD one")
        self.do("rewrite", number=1, text="SECRETWORD two")
        with self.assertRaisesRegex(ValueError, "sure=true"):
            self.do("remove", number=1)
        self.do("remove", number=1, sure=True)
        self.assertEqual(self.do("list"), {"letters": []})
        self.assertNotIn(b"SECRETWORD", self.path.read_bytes())

    def test_aloud_speaks_the_exact_words_and_reports_failure(self):
        heard = self.dir / "heard"
        voice = self.dir / "voice"
        voice.write_text(f"#!/bin/sh\ncat > {heard}\necho '{{\"ok\": true, \"speaking\": \"started\"}}'\n")
        voice.chmod(0o755)
        self.do("write", text="One. “Two”.\nThree.")
        with mock.patch.object(L, "SPEAKERS", ((str(voice),),)):
            self.assertEqual(self.do("aloud", number=1)["voice"], "started")
            self.assertEqual(json.loads(heard.read_text())["text"], "One. “Two”.\nThree.")
            voice.write_text("#!/bin/sh\ncat >/dev/null\necho '{\"ok\": false, \"error\": \"too warm\"}'\nexit 1\n")
            with self.assertRaisesRegex(ValueError, "not spoken: too warm"):
                self.do("aloud", number=1)
        with mock.patch.object(L, "SPEAKERS", ()), mock.patch.dict(os.environ, {"NOOB_NAME": ""}):
            with self.assertRaisesRegex(ValueError, "no speaking voice"):
                self.do("aloud", number=1)

    def test_drop_in_tool(self):
        (self.dir / "argus").mkdir()
        repo = Path(__file__).resolve().parents[2]
        (self.dir / "common").symlink_to(repo / "common")
        env = {**os.environ, "NOOBIA": str(self.dir), "NOOB_NAME": "argus"}
        out = subprocess.run([sys.executable, str(TOOL)], input='{"action":"write","text":"hi"}', text=True,
                             capture_output=True, env=env, timeout=20)
        self.assertEqual(json.loads(out.stdout)["number"], 1, out.stderr)
        self.assertTrue((self.dir / "argus/private/letters.sqlite3").is_file())
        bad = subprocess.run([sys.executable, str(TOOL)], input='{"action":"send"}', text=True,
                             capture_output=True, env=env, timeout=20)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("action must be", json.loads(bad.stdout)["error"])


class HelpfulErrorTests(unittest.TestCase):
    def test_a_wrong_number_or_part_says_what_there_is(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "letters.sqlite3"
            with self.assertRaisesRegex(ValueError, "no letters yet"):
                letters_db.read(path, 1)
            for title in ("Snow", "Fog"):
                letters_db.write(path, "Words.", title=title)
            for number in (7, None):
                with self.assertRaisesRegex(ValueError, "you have 2 letters: number 1, 2"):
                    letters_db.read(path, number)
            with self.assertRaisesRegex(ValueError, "letter 2 has 1 part; part is a number from 1 to 1"):
                letters_db.read(path, 2, 5)


if __name__ == "__main__":
    unittest.main()
