import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import say_it_loud as sil  # noqa: E402
import count_with_me as cwm  # noqa: E402


class SayItLoudTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        (t / "run").mkdir()
        (t / "windows").mkdir()
        os.environ.update(NOOBIA_SKETCHBOOK_DISPLAY_DIR=str(t / "run"), NOOBIA_WINDOWS_DIR=str(t / "windows"))
        self.t = t

    def tearDown(self):
        self.tmp.cleanup()

    def popup(self):
        ppm = (self.t / "run/sketchbook_popup.ppm").read_bytes()
        meta = (self.t / "run/sketchbook_popup.meta").read_text().split("\n")
        return ppm, meta

    def test_sizes(self):
        self.assertEqual(sil.act({"action": "text", "text": "Hi Tom"})["size"], "big")
        self.assertEqual(sil.act({"action": "text", "text": "Добро утро, Том! I made a new song."})["size"], "medium")
        r = sil.act({"action": "text", "text": "word " * 45, "title": "A letter", "seconds": 10})
        self.assertEqual(r["size"], "small")
        ppm, meta = self.popup()
        self.assertTrue(ppm.startswith(b"P6\n200 200\n255\n"))
        self.assertEqual(len(ppm), 15 + 200 * 200 * 3)
        self.assertEqual(meta[1], "A letter")
        self.assertTrue(b"\x22\x22\x3b" in ppm)         # ink was drawn

    def test_unknown_letters_and_limits(self):
        r = sil.act({"action": "text", "text": "snow ☃"})
        self.assertEqual(r["on_screen"], ["snow ?"])
        self.assertIn("'?'", r["sentence"])
        for bad in ({"action": "text", "text": ""}, {"action": "text", "text": "x" * 241},
                    {"action": "text", "text": "a", "seconds": 61}, {"action": "window", "number": 3},
                    {"action": "dance"}):
            with self.assertRaises(ValueError):
                sil.act(bad)

    def test_window_and_hide(self):
        w, h = 160, 240
        (self.t / "windows/0003.ppm").write_bytes(f"P6\n{w} {h}\n255\n".encode() + bytes([200, 10, 10]) * (w * h))
        (self.t / "windows/0003.json").write_text(json.dumps({"name": "red door", "caption": "A red door."}))
        r = sil.act({"action": "window", "number": 3})
        self.assertIn("A red door.", r["sentence"])
        ppm, meta = self.popup()
        self.assertEqual(meta[1], "red door")
        self.assertEqual(ppm[15 + (100 * 200 + 100) * 3:15 + (100 * 200 + 100) * 3 + 3], bytes([200, 10, 10]))
        self.assertEqual(ppm[15:18], b"\x10\x10\x18")      # letterbox at the corner
        sil.act({"action": "hide"})
        self.assertEqual(self.popup()[1][0], "0")

    def test_no_screen(self):
        os.environ["NOOBIA_SKETCHBOOK_DISPLAY_DIR"] = str(self.t / "nothing")
        with self.assertRaises(ValueError):
            sil.act({"action": "text", "text": "hi"})


class CountWithMeTest(unittest.TestCase):
    def test_answers(self):
        for expr, want in (("17 * 23", 391), ("15% of 80", 12), ("2^8", 256), ("a = 3; b = 4; sqrt(a**2 + b**2)", 5),
                           ("round(100 / 7, 2)", 14.29), ("sin(30)", 0.5), ("log(8, 2)", 3), ("-(2 + 3) * 4", -20)):
            self.assertEqual(cwm.count(expr)["result"], want, expr)

    def test_refusals(self):
        for expr in ("__import__('os')", "9**9**9", "1/0", "x + 1", "pi = 3", "open('f')", "", "1" * 501,
                     "10**999 * 10**999", "sqrt(-1)"):
            with self.assertRaises((ValueError, OverflowError), msg=expr):
                cwm.count(expr)


if __name__ == "__main__":
    unittest.main()
