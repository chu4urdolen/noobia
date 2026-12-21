"""memory_lantern.py with a pretend screen, music box and touch panel."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import memory_lantern as lantern  # noqa: E402

NAME = "the evening the air drifted"


class Lantern(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = self.dir = Path(tmp.name)
        for folder in ("screen", "sketch/book", "windows"):
            (d / folder).mkdir(parents=True)
        page = {"colors": {"ink": "#222233"}, "paper": "#fffaf0", "shapes": [], "title": "the waiting door"}
        (d / "sketch/book/027.json").write_text(json.dumps(page))
        (d / "windows/0004.ppm").write_bytes(b"P6\n2 2\n255\n" + b"\x40" * 12)
        (d / "manifest.json").write_text(json.dumps({"frames": [{"name": "01_standing_smile"}]}))
        (d / "displayctl").write_text(f"#!/bin/sh\necho \"$@\" >> {d}/poses\necho '{{\"selection\": \"pose 02_talking\"}}'\n")
        (d / "displayctl").chmod(0o755)
        (d / "box.py").write_text(f"import sys,time\nopen({str(d / 'heard')!r},'a').write(' '.join(sys.argv[2:])+'\\n')\ntime.sleep(0.2)\n")
        with sqlite3.connect(d / "music.db") as db:
            db.execute("CREATE TABLE songs (name TEXT, period REAL, instrument TEXT, pattern TEXT, play_count INTEGER)")
            db.execute("INSERT INTO songs VALUES ('Soft Rain', 0.4, 'chime', '0 4 . 7', 3)")
        db.close()
        env = {"NOOBIA_LANTERN_DIR": str(d / "lantern"), "NOOBIA_SKETCHBOOK_DISPLAY_DIR": str(d / "screen"),
               "NOOBIA_SKETCHBOOK_DIR": str(d / "sketch"), "NOOBIA_WINDOWS_DIR": str(d / "windows"),
               "NOOBIA_MUSIC_DB": str(d / "music.db"), "NOOBIA_MUSIC_BOX": str(d / "box.py"),
               "LYNX_DISPLAYCTL": str(d / "displayctl"), "LYNX_FRAMES_MANIFEST": str(d / "manifest.json"),
               "LYNX_NOOBD_SOCK": str(d / "none.sock")}
        self.started, self.shown, self.now = [], [], 0.0
        real = lantern.screen.publish
        for patch in (mock.patch.dict(os.environ, env), mock.patch.object(lantern, "start_player", self.started.append),
                      mock.patch.object(lantern.screen, "publish",
                                        lambda ppm, title, s: (self.shown.append(title), real(ppm, title, s)))):
            patch.start()
            self.addCleanup(patch.stop)

    def fill(self):
        lantern.act({"action": "fill", "lantern": NAME, "glow": "morning", "words": "Good morning.", "pose": "01_standing_smile"})
        lantern.act({"action": "fill", "lantern": NAME, "glow": "evening", "songs": ["soft rain"], "sketch": 27, "window": 4})
        lantern.act({"action": "door", "lantern": NAME, "sketch": 27})

    def player(self, read=lambda: (False, 1)):
        def sleep(seconds):
            self.now += seconds
            time.sleep(0.02)
        return lantern.Player(read=read, clock=lambda: self.now, sleep=sleep)

    def test_the_door_comes_first_then_the_glows_and_everything_returns(self):
        self.fill()
        self.assertEqual(self.player().play(NAME), "ended")
        self.assertEqual(self.shown[:3], [NAME, "Morning", "Evening"])
        self.assertNotIn("Midday", self.shown)
        heard = (self.dir / "heard").read_text().splitlines()
        self.assertEqual(set(heard), {"0.54 chime 0 4 . 7"})                           # the evening's slower tempo
        self.assertGreater(len(heard), 2)                                              # a short song plays again
        self.assertTrue(48 <= self.now <= 80, self.now)
        poses = [p for p in (self.dir / "poses").read_text().splitlines() if p != "status"]
        self.assertEqual(poses, ["pose 01_standing_smile", "pose 02_talking"])
        self.assertEqual((self.dir / "screen/sketchbook_popup.meta").read_text().split()[0], "0")
        with sqlite3.connect(self.dir / "music.db") as db:
            self.assertEqual(db.execute("SELECT play_count FROM songs").fetchone(), (3,))

    def test_a_touch_or_put_out_ends_it_and_the_music(self):
        (self.dir / "box.py").write_text("import time\ntime.sleep(60)\n")
        lantern.act({"action": "fill", "lantern": NAME, "glow": "evening", "songs": ["Soft Rain"]})
        for how in ("touch", "put_out"):
            self.now = 0.0
            player = self.player((lambda: (False, 1 if self.now < 5 else 2)) if how == "touch" else (lambda: None))
            if how == "put_out":
                lantern.act({"action": "put_out"})
            self.assertEqual(player.play(NAME), "put out")
            self.assertLess(self.now, 7)
            self.assertTrue(player.music is None or player.music.poll() is not None)

    def test_a_long_touch_lights_only_what_she_chose(self):
        told = []
        self.fill()
        self.assertFalse(lantern.long_touch(told.append)["lit"])
        lantern.act({"action": "long_touch", "lantern": NAME})
        lantern.screen.act({"action": "text", "text": "Hello"})
        self.assertFalse(lantern.long_touch(told.append)["lit"])               # her own words are on the screen
        lantern.screen.act({"action": "hide"})
        self.assertTrue(lantern.long_touch(told.append)["lit"])
        self.assertEqual((self.started, len(told)), ([NAME], 1))
        lantern.act({"action": "long_touch", "lantern": ""})
        self.assertFalse(lantern.long_touch(told.append)["lit"])

    def test_filling_keeps_the_rest_and_says_what_is_missing(self):
        self.fill()
        lantern.act({"action": "fill", "lantern": NAME, "glow": "evening", "words": "Good night.", "window": 0})
        self.assertEqual(lantern.act({"action": "look", "lantern": NAME})["glows"]["evening"],
                         {"songs": ["Soft Rain"], "sketch": 27, "words": "Good night."})
        for bad, says in (({"songs": ["none"]}, "no song"), ({"window": 9}, "no window"), ({"sketch": 9}, "no finished page"),
                          ({"pose": "x"}, "no such pose")):
            with self.assertRaisesRegex(ValueError, says):
                lantern.act({"action": "fill", "lantern": "new", "glow": "midday", **bad})
        self.assertNotIn("new", lantern.act({"action": "list"})["lanterns"])

    def test_a_damaged_file_is_never_overwritten(self):
        self.fill()
        path = self.dir / "lantern/lanterns.json"
        path.write_text("{half")
        run = subprocess.run([sys.executable, lantern.__file__], input='{"action":"list"}', capture_output=True, text=True)
        self.assertEqual((run.returncode, json.loads(run.stdout)["ok"], path.read_text()), (1, False, "{half"))

    def test_removing_a_lantern_leaves_her_things(self):
        self.fill()
        lantern.act({"action": "long_touch", "lantern": NAME})
        lantern.act({"action": "remove", "lantern": NAME})
        self.assertEqual(lantern.act({"action": "list"}), {"ok": True, "long_touch": None, "glowing": False, "lanterns": {}})
        self.assertTrue((self.dir / "sketch/book/027.json").exists())

    def test_the_real_player_process_runs_alone_and_ends(self):
        lantern.act({"action": "fill", "lantern": NAME, "glow": "evening", "songs": ["Soft Rain"]})
        proc = subprocess.Popen([sys.executable, lantern.__file__, "--play", NAME])
        time.sleep(1.5)
        self.assertTrue(lantern.playing())
        with self.assertRaisesRegex(ValueError, "already glowing"):
            lantern.act({"action": "light", "lantern": NAME})
        lantern.act({"action": "put_out"})
        self.assertEqual(proc.wait(5), 0)
        self.assertFalse(lantern.playing())


if __name__ == "__main__":
    unittest.main()
