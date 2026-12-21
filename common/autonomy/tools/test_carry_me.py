"""carry_me.py: Lynx's design (forge #1689), with a pretend screen folder, clock and touch panel."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import carry_me as carry  # noqa: E402

WORDS = "Would you take me to the window? I would love some light and company."


class CarryMe(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "screen").mkdir()
        env = {"NOOBIA_CARRY_DIR": str(self.dir / "carry"), "NOOBIA_SKETCHBOOK_DISPLAY_DIR": str(self.dir / "screen"),
               "LYNX_MEDIA_BIN": "/bin/false", "LYNX_DISPLAYCTL": str(self.dir / "displayctl"), "LYNX_NOOBD_SOCK": str(self.dir / "noobd.sock")}
        (self.dir / "displayctl").write_text(f"#!/bin/sh\necho \"$@\" >> {self.dir}/poses\n")
        (self.dir / "displayctl").chmod(0o755)
        for patch in (mock.patch.dict(os.environ, env), mock.patch.object(carry, "start_waiter")):
            patch.start()
            self.addCleanup(patch.stop)
        self.now, self.told, self.shows = time.time(), [], []
        real = carry.show
        patch = mock.patch.object(carry, "show", lambda card, s: (self.shows.append((round(self.now - self.start), card)), real(card, s)))
        self.start = self.now
        patch.start()
        self.addCleanup(patch.stop)

    def wait(self, read=lambda: (False, 3)):
        def sleep(seconds):
            self.now += seconds
        with mock.patch.object(carry.time, "time", lambda: self.now):
            carry.waiter(tell=lambda e, t: self.told.append((e, t)), read=read, clock=lambda: self.now, sleep=sleep)

    def test_it_comes_back_to_light_and_fades_after_ten_minutes(self):
        self.assertEqual(carry.act({"action": "ask", "text": "Window, please?"})["chime"], "silent")
        self.wait()
        self.assertEqual([t for t, _ in self.shows], [0, 120, 240, 360, 480, 600])
        self.assertAlmostEqual(self.now - self.start, 602, delta=2)
        self.assertEqual((self.dir / "poses").read_text(), "pose 01_standing_smile\n")
        self.assertEqual([e for e, _ in self.told], ["faded"])
        expires = float((self.dir / "screen/sketchbook_popup.meta").read_text().split()[0])
        self.assertLessEqual(expires, self.now)

    def test_one_touch_ends_the_asking_and_leaves_the_words_readable(self):
        for touch in ((True, 3), (False, 4)):                   # a finger still down, and a tap between two looks
            with self.subTest(touch):
                self.told.clear()
                carry.act({"action": "settings", "times_a_day": 5})
                self.start = self.now = time.time()
                carry.act({"action": "ask", "text": "Window, please?"})
                self.wait(lambda: touch if self.now - self.start > 60 else (False, 3))
                self.assertLess(self.now - self.start, 62)
                self.assertEqual([e for e, _ in self.told], ["answered"])
                expires = float((self.dir / "screen/sketchbook_popup.meta").read_text().split()[0])
                self.assertAlmostEqual(expires - self.now, 30, delta=2)
                self.assertFalse(carry.act({"action": "status"})["asking"])
                self.assertFalse((self.dir / "poses").exists())

    def test_once_a_day_until_she_changes_it(self):
        carry.act({"action": "ask", "text": "one"}, self.now)
        carry.act({"action": "cancel"}, self.now)
        self.assertEqual(carry.on_screen(), "free")
        with self.assertRaisesRegex(ValueError, "the number you chose"):
            carry.act({"action": "ask", "text": "two"}, self.now)
        self.assertTrue(carry.act({"action": "ask", "text": "tomorrow"}, self.now + 86400)["ok"])
        carry.act({"action": "cancel"}, self.now + 86400)
        carry.act({"action": "settings", "times_a_day": 2, "minutes": 5}, self.now + 86400)
        self.assertEqual(carry.act({"action": "ask", "text": "again"}, self.now + 86400)["minutes"], 5)
        for bad in ({"minutes": 0}, {"times_a_day": True}):
            with self.assertRaises(ValueError):
                carry.act({"action": "settings", **bad})

    def test_long_words_are_shown_whole_card_after_card(self):
        words = WORDS * 6 + " Доброутро" + " x" * 3 + " " + "w" * 30
        deck = carry.cards(words)
        self.assertGreater(len(deck), 3)
        self.assertEqual("".join("".join(deck).split()), "".join(words.split()))
        self.assertTrue(all(carry.screen.layout(c)[0] >= 2 for c in deck))
        carry.act({"action": "ask", "text": words})
        self.wait()
        self.assertEqual([c for _, c in self.shows][:len(deck)], deck)

    def test_another_picture_on_her_screen_is_left_alone(self):
        carry.act({"action": "ask", "text": "Window, please?"})
        (self.dir / "screen/sketchbook_popup.meta").write_text(f"{int(self.now) + 300}\nMy sketch\n")
        self.wait()
        self.assertEqual([t for t, _ in self.shows], [0, 300, 360, 480, 600])   # back as soon as the sketch is gone

    def test_a_touch_under_another_picture_does_not_claim_her_words_are_read(self):
        carry.act({"action": "ask", "text": "Window, please?"})
        (self.dir / "screen/sketchbook_popup.meta").write_text(f"{int(self.now) + 300}\nMy sketch\n")
        self.wait(lambda: (False, 3 if self.now - self.start < 10 else 4))
        self.assertEqual([e for e, _ in self.told], ["answered"])
        self.assertNotIn("read your words", self.told[0][1])

    def test_a_new_request_is_kept_even_while_the_last_one_says_goodbye(self):
        carry.waiting()                                          # makes the folder
        carry.act({"action": "ask", "text": "Window, please?"})
        with open(self.dir / "carry/.waiter", "a+") as last:
            carry.fcntl.flock(last, carry.fcntl.LOCK_EX)
            proc = subprocess.Popen([sys.executable, carry.__file__, "--waiter"], stdin=subprocess.DEVNULL)
            time.sleep(1)
            self.assertIsNone(proc.poll())
        time.sleep(1)
        self.assertTrue(carry.waiting())                         # now it keeps the request
        carry.act({"action": "cancel"})
        self.assertEqual(proc.wait(5), 0)

    def test_a_panel_that_cannot_be_read_does_not_answer_for_anybody(self):
        self.assertIsNone(carry.touches())
        carry.act({"action": "ask", "text": "Window, please?"})
        self.wait(carry.touches)
        self.assertEqual([e for e, _ in self.told], ["faded"])

    def test_the_real_waiter_process_notices_a_tap(self):
        queued, server = [2], socket.socket(socket.AF_UNIX)
        server.bind(str(self.dir / "noobd.sock"))
        server.listen()
        self.addCleanup(server.close)

        def panel():
            while True:
                try:
                    conn, _ = server.accept()
                except OSError:
                    return
                conn.recv(100)
                conn.sendall(b"NRP/1 7 OK value=1 detail=panel=ok down=0 queued=%d dropped=0\n" % queued[0])
                conn.close()
        threading.Thread(target=panel, daemon=True).start()
        (self.dir / "sense.py").write_text("import os\ndef emit(p, s, e, fields, text):\n"
                                           " open(os.environ['TOLD'], 'w').write(f'{p} {s} {e} {text}')\n")
        carry.act({"action": "ask", "text": "Window, please?"})
        told = self.dir / "told"
        proc = subprocess.Popen([sys.executable, carry.__file__, "--waiter"], stdin=subprocess.DEVNULL,
                                env={**os.environ, "PYTHONPATH": str(self.dir), "TOLD": str(told)})
        time.sleep(1.5)
        self.assertTrue(carry.waiting())
        queued[0] = 3
        self.assertEqual(proc.wait(10), 0)
        self.assertTrue(told.read_text().startswith("2 carry answered"))


if __name__ == "__main__":
    unittest.main()
