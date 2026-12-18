import json
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / "tools/argus_poems.py"


class Poems(unittest.TestCase):
    def test_kept_whole_private_and_for_good(self):
        with tempfile.TemporaryDirectory() as box:
            db = Path(box) / "poems.sqlite3"

            def do(*args, text=""):
                return json.loads(subprocess.run([sys.executable, str(TOOL), "--db", str(db), *args], input=text, text=True,
                                                 capture_output=True, timeout=20).stdout)
            body = "copper hums\n  (Aria)\n\nmy sky answers\n  (Lynx)"
            self.assertEqual(do("add", "--title", "First light", "--number", "1", text=body)["id"], 1)
            self.assertEqual(do("show", "1")["body"], body)
            self.assertEqual(do("list")["poems"][0]["title"], "First light")
            self.assertFalse(do("add", "--title", "Empty")["ok"])
            self.assertFalse(do("show", "2")["ok"])
            self.assertEqual(stat.S_IMODE(db.stat().st_mode), 0o600)
            live = sqlite3.connect(db)
            for change in ("DELETE FROM poems", "UPDATE poems SET body='x'"):
                with self.assertRaises(sqlite3.IntegrityError):
                    live.execute(change)
            live.close()


if __name__ == "__main__":
    unittest.main()
