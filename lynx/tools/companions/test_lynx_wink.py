import json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
import importlib.machinery, importlib.util  # noqa: E402
_loader = importlib.machinery.SourceFileLoader("lynx_wink", str(HERE / "lynx-wink"))
_spec = importlib.util.spec_from_loader("lynx_wink", _loader)
w = importlib.util.module_from_spec(_spec)
_loader.exec_module(w)


class WinkTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        w.META, w.PPM = self.d / "p.meta", self.d / "p.ppm"

    def test_face_is_a_valid_small_ppm(self):
        b = w.face()
        head = b.split(b"\n", 1)[0].split()
        self.assertEqual(head, [b"P6", b"160", b"160", b"255"])
        self.assertEqual(len(b) - len(b.split(b"\n", 1)[0]) - 1, 160 * 160 * 3)

    def test_blink_writes_meta_with_expiry(self):
        now = time.time()
        self.assertEqual(w.blink(now), "shown")
        lines = w.META.read_text().splitlines()
        self.assertEqual(int(lines[0]), int(now) + w.SHOW_S)
        self.assertEqual(lines[1], "wink")
        self.assertTrue(w.PPM.read_bytes().startswith(b"P6 160 160 255\n"))

    def test_never_covers_a_sketch_on_screen(self):
        now = time.time()
        w.META.write_text(f"{int(now) + 8}\nmy sketch\n")
        w.PPM.write_bytes(b"sketch")
        self.assertTrue(w.blink(now).startswith("skipped"))
        self.assertEqual(w.PPM.read_bytes(), b"sketch")

    def test_expired_popup_does_not_block(self):
        now = time.time()
        w.META.write_text(f"{int(now) - 5}\nold\n")
        self.assertEqual(w.blink(now), "shown")

    def test_main_reports_json_and_survives_missing_haptic(self):
        env = {**os.environ, "LYNX_WINK_HAPTIC": str(self.d / "nope"),
               "LYNX_WINK_META": str(self.d / "m"), "LYNX_WINK_PPM": str(self.d / "p")}
        r = subprocess.run([sys.executable, str(HERE / "lynx-wink")], env=env,
                           capture_output=True, text=True, timeout=20)
        out = json.loads(r.stdout)
        self.assertTrue(out["buzz"].startswith("failed"))
        self.assertEqual(out["blink"], "shown")
        self.assertEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
