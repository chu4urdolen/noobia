import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import my_windows as mw  # noqa: E402


class FakeFrame:
    """Stands in for lynx_camera_frame: same names, no hardware, no network."""
    CAMERAS = {"front": {"w": 64, "h": 48, "phase": "gbrg"}, "wide": {"w": 96, "h": 72}, "back": {"w": 32, "h": 24}}

    class CameraBusy(Exception):
        pass

    def __init__(self, fail=()):
        self.fail, self.captions = set(fail), {"front": "A smiling man.", "wide": "A desk with a lamp."}

    def disabled(self):
        return None

    class _Lock:
        def __init__(self, wait_s):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

    def capture(self, camera):
        if camera in self.fail:
            return None, "no frame"
        w, h = self.CAMERAS[camera]["w"], self.CAMERAS[camera]["h"]
        # a red-ish left half, a blue-ish right half (RGGB cells)
        raw = bytearray(w * h)
        for y in range(h):
            for x in range(w):
                red = (y % 2 == 0 and x % 2 == 0)
                blue = (y % 2 == 1 and x % 2 == 1)
                raw[y * w + x] = (200 if red else 30) if x < w // 2 else (200 if blue else 30)
        self._last = camera
        return bytes(raw), "captured"

    def detect(self, raw, w, h, phase="rggb"):
        cam = "front" if w == 64 else "wide"
        FakeFrame.detect.last_caption = self.captions[cam]
        FakeFrame.detect.last_dark = False
        return ([{"label": "person"}] if cam == "front" else [{"label": "lamp"}, {"label": "laptop"}]), "detected"

    def clean_caption(self, t):
        return t

    def clean_label(self, l):
        return l


class MyWindowsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["NOOBIA_WINDOWS_DIR"] = self.tmp.name
        os.environ["NOOBIA_WINDOWS_RAW_DIR"] = os.path.join(self.tmp.name, "raw")
        self.spawned, self.told = [], []
        mw.spawn_seeing = lambda n: self.spawned.append(n)

    def keep_and_see(self, req, frame):
        r = mw.act(req, frame)
        mw.see(r["window"], frame, emit=lambda n, t: self.told.append(t))
        return r

    def tearDown(self):
        self.tmp.cleanup()

    def test_keep_list_look_name_compare(self):
        r = mw.act({"action": "keep", "name": "Tom's desk"}, FakeFrame())
        self.assertTrue(r["ok"])
        self.assertEqual(self.spawned, [1])
        self.assertIn("still looking", mw.act({"action": "look", "number": 1})["sentence"])
        self.assertEqual(len(os.listdir(os.path.join(self.tmp.name, "raw"))), 2)
        mw.see(1, FakeFrame(), emit=lambda n, t: self.told.append(t))
        self.assertEqual(os.listdir(os.path.join(self.tmp.name, "raw")), [])      # raw frames gone
        self.assertEqual(self.told, ['Window 1 "Tom\'s desk": in front: A smiling man.; behind: A desk with a lamp.']) 
        ppm = Path(self.tmp.name, "0001.ppm").read_bytes()
        self.assertTrue(ppm.startswith(b"P6\n160 240\n255\n"))
        self.assertEqual(len(ppm), len(b"P6\n160 240\n255\n") + 160 * 240 * 3)
        f = FakeFrame()
        f.captions["wide"] = "An empty desk."
        f.detect = lambda raw, w, h, phase="rggb": (FakeFrame.detect(f, raw, w, h, phase)[0][:1] if w == 64 else [{"label": "lamp"}], "detected")
        self.keep_and_see({"action": "keep"}, f)
        listing = mw.act({"action": "list"})
        self.assertEqual(listing["count"], 2)
        self.assertTrue(listing["windows"][0].startswith("2. "))
        self.assertIn("Tom's desk", mw.act({"action": "look", "number": 1})["sentence"])
        mw.act({"action": "name", "number": 2, "name": "after"})
        cmp = mw.act({"action": "compare", "number": 1, "other": 2})
        self.assertEqual(cmp["gone"], ["laptop"])
        self.assertIn("lamp", cmp["both"])

    def test_one_camera_fails_still_kept(self):
        r = self.keep_and_see({"action": "keep"}, FakeFrame(fail={"front"}))
        self.assertTrue(r["ok"])
        self.assertEqual(r["errors"], ["front: no frame"])
        self.assertEqual(self.told, ["Window 1: behind: A desk with a lamp."])

    def test_detection_failure_still_cleans_up(self):
        f = FakeFrame()
        mw.act({"action": "keep"}, f)
        f.detect = lambda raw, w, h, phase="rggb": (None, "Nexus detection unreachable: URLError")
        mw.see(1, f, emit=lambda n, t: self.told.append(t))
        self.assertEqual(os.listdir(os.path.join(self.tmp.name, "raw")), [])
        card = json.loads(Path(self.tmp.name, "0001.json").read_text())
        self.assertFalse(card["seeing"])
        self.assertEqual(card["back"]["note"], "Nexus detection unreachable: URLError")

    def test_both_fail_nothing_kept(self):
        with self.assertRaises(ValueError):
            mw.act({"action": "keep"}, FakeFrame(fail={"front", "wide"}))
        self.assertEqual(mw.numbers(), [])

    def test_full_album_refuses_and_deletes_nothing(self):
        for n in range(1, mw.MAX_WINDOWS + 1):
            Path(self.tmp.name, f"{n:04d}.json").write_text(json.dumps({"number": n}))
        with self.assertRaises(ValueError) as e:
            mw.act({"action": "keep"}, FakeFrame())
        self.assertIn("Nothing is deleted", str(e.exception))
        self.assertEqual(len(mw.numbers()), mw.MAX_WINDOWS)

    def test_thumbnail_colours(self):
        f = FakeFrame()
        raw, _ = f.capture("wide")
        rgb = mw.thumbnail(raw, 96, 72, "rggb")
        left, right = rgb[(60 * 160 + 10) * 3:(60 * 160 + 10) * 3 + 3], rgb[(60 * 160 + 150) * 3:(60 * 160 + 150) * 3 + 3]
        self.assertGreater(left[0], left[2])     # red side is red
        self.assertGreater(right[2], right[0])   # blue side is blue

    def test_unknown_window(self):
        with self.assertRaises(ValueError):
            mw.act({"action": "look", "number": 7})


if __name__ == "__main__":
    unittest.main()
