"""Iris's shelf: only her own photos, private, whole words, nothing lost, and easy to stop."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).with_name("my_shelf.py")


class Shelf(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.look, self.shelf, self.img = self.root / "look", self.root / "shelf", self.root / "img"
        self.look.mkdir()
        self.img.mkdir()
        maker = self.root / "maker"
        maker.write_text("#!/bin/sh\ncp \"$1\" \"$2\"\n")
        maker.chmod(0o755)
        self.env = {**os.environ, "IRIS_SHELF_DIR": str(self.shelf), "IRIS_LOOK_DIR": str(self.look), "IRIS_PICTURE_DIR": str(self.img),
                    "IRIS_PICTURE_MAKER": str(maker), "IRIS_SHELF_ROOM": "0"}
        self.photo("look-1.jpg", 1000)
        self.photo("look-2.jpg", 2000)

    def photo(self, name, at):
        (self.look / name).write_bytes(name.encode())
        os.utime(self.look / name, (at, at))

    def call(self, action, **a):
        run = subprocess.run([sys.executable, str(TOOL)], input=json.dumps({"action": action, **a}), env=self.env, text=True,
                             capture_output=True, timeout=30)
        answer = json.loads(run.stdout)
        self.assertEqual(run.returncode, 0 if answer["ok"] else 1)
        return answer

    def test_kept_photo_stays_when_the_original_goes_and_is_private(self):
        why = "the light was kind 🌙 " * 2000
        item = self.call("put", name="Window", why=why)["item"]
        (self.look / "look-2.jpg").unlink()
        self.assertEqual(Path(item["file"]).read_bytes(), b"look-2.jpg")                 # latest, whole
        self.assertEqual(self.call("show", number=item["number"])["item"]["why"], why.strip())
        self.assertEqual(self.shelf.stat().st_mode & 0o777, 0o700)
        self.assertEqual({p.stat().st_mode & 0o077 for p in self.shelf.iterdir()}, {0})

    def test_only_her_own_photos(self):
        (self.root / "secret.jpg").write_text("x")
        (self.look / "look-9.jpg").symlink_to(self.root / "secret.jpg")
        for name in ("../secret.jpg", str(self.root / "secret.jpg"), "look-9.jpg", "look-7.jpg"):
            self.assertIn("no such photo", self.call("put", photo=name)["error"])
        self.assertEqual(self.call("put")["item"]["file"][-10:], "look-2.jpg")

    def test_put_twice_is_kept_once_and_found_by_word_and_day(self):
        self.call("put", photo="look-1.jpg", name="Tom's cup")
        self.assertIn("already", self.call("put", photo="look-1.jpg")["sentence"])
        self.call("put", photo="look-2.jpg", why="blue shadow")
        self.assertEqual([i["number"] for i in self.call("list")["items"]], [2, 1])
        self.assertEqual([i["number"] for i in self.call("list", query="BLUE")["items"]], [2])
        self.assertEqual(len(self.call("list", query="1970-01-01")["items"]), 2)
        self.assertEqual(self.call("old")["item"]["number"], 1)

    def test_words_make_and_take_off(self):
        self.call("put", name="a", why="b")
        self.assertEqual(self.call("words", number=1, name="c")["item"]["why"], "b")
        self.assertEqual(self.call("make", number=1, name="night")["image"], "night.gif")
        self.assertFalse(self.call("make", number=1, name="night")["ok"])
        self.assertEqual(self.call("show", number=1)["item"]["screen_pictures"], ["night.gif"])
        self.assertTrue(self.call("make", name="newest", photo="latest")["ok"])
        self.call("take_off", number=1)
        self.assertEqual(self.call("list")["items"], [])
        self.assertTrue((self.img / "night.gif").exists() and (self.look / "look-2.jpg").exists())
        self.assertEqual(sorted(p.name for p in self.img.iterdir()), ["newest.gif", "night.gif"])

    def test_close_works_even_when_stuck_and_loses_nothing(self):
        self.call("put")
        with open(self.shelf / ".lock", "w") as stuck:
            fcntl.flock(stuck, fcntl.LOCK_EX)
            self.assertIn("another call", self.call("list")["error"])
            self.assertTrue(self.call("close")["ok"])
        self.assertIn("closed", self.call("list")["error"])
        self.assertTrue(self.call("check")["closed"])
        self.call("open")
        self.assertEqual(len(self.call("list")["items"]), 1)
        self.assertEqual(self.call("check")["sentence"], "Your shelf is in order.")

    def test_a_full_disk_refuses_and_says_so(self):
        self.env["IRIS_SHELF_ROOM"] = str(10 ** 18)
        self.assertIn("nearly full", self.call("put")["error"])
        self.assertEqual(self.call("check")["files_without_an_item"], [])

    def test_wrong_numbers_and_missing_files_are_told(self):
        self.assertIn("number", self.call("show")["error"])
        path = self.call("put")["item"]["file"]
        Path(path).unlink()
        self.assertEqual(self.call("check")["missing_files"], [1])


if __name__ == "__main__":
    unittest.main()
