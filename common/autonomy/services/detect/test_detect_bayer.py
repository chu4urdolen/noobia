"""POST /detect_bayer: Lynx's raw CAMSV frames decoded and detected on Nexus."""
from __future__ import annotations

import io
import json
from pathlib import Path
import threading
import unittest
import urllib.error
import urllib.request

try:
    from . import service
except ImportError:
    import service

REAL_FRAME = Path("/noobia/lynx/logs/camera-camsv-frame-1795289981388760796/download_frame.stdout")


class FakeDetector:
    """Different answers per image orientation, so merging can be checked."""
    model_loaded = True
    engine = "fake"
    tpu_available = False

    def __init__(self):
        self.calls = []

    def detect_raw(self, image_bytes, min_confidence=0.5):
        from PIL import Image
        with Image.open(io.BytesIO(image_bytes)) as img:
            w, h = img.size
        self.calls.append((w, h))
        if w > h:   # native (landscape) frame
            return [{"label": "cat", "confidence": 0.61}, {"label": "cell phone", "confidence": 0.55}]
        return [{"label": "cat", "confidence": 0.83}]   # upright variants


class DetectBayerTest(unittest.TestCase):
    def setUp(self):
        self.fake = FakeDetector()
        self._orig_detector = service.DetectRequestHandler.detector
        service.DetectRequestHandler.detector = self.fake
        self._orig_vision = service.VISION_URL
        self._orig_oculus = service.OCULUS_URL
        service.VISION_URL = "http://127.0.0.1:9/none"   # strong models absent in unit tests
        service.OCULUS_URL = "http://127.0.0.1:9/none"
        self.server = service.make_server("127.0.0.1", 0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        service.DetectRequestHandler.detector = self._orig_detector
        service.VISION_URL = self._orig_vision
        service.OCULUS_URL = self._orig_oculus

    def post(self, path, body):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_merges_variants_by_label_keeping_highest_confidence(self):
        code, body = self.post("/detect_bayer", bytes(range(256)) * 7500)  # 1,920,000 bytes
        self.assertEqual(code, 200, body)
        self.assertEqual(body["objects"][0], {"label": "cat", "confidence": 0.83})
        self.assertIn({"label": "cell_phone", "confidence": 0.55}, body["objects"])
        self.assertEqual(body["variants"], 3)
        self.assertTrue(body["model_loaded"])
        self.assertEqual(sorted(set(self.fake.calls)), [(1200, 1600), (1600, 1200)])

    def test_dark_frames_are_developed(self):
        """Shape, contrast and neutral colour. Whether it helps recognition was measured on real night frames."""
        import io
        import numpy as np
        from PIL import Image
        rng = np.random.default_rng(1)
        frame = np.full((1200, 1600), 18.0)
        frame[400:800, 600:1000] = 30.0                                       # a lit patch in a dark room
        raw = np.clip(rng.normal(frame, 4.0), 0, 255).astype(np.uint8).tobytes()
        img = Image.open(io.BytesIO(service.develop_dark(raw, 1600, 1200)))
        self.assertEqual(img.size, (400, 300))
        a = np.asarray(img).astype(float)
        patch, rest = a[120:180, 170:230], a[:60]
        self.assertGreater(patch.mean() - rest.mean(), 60)
        self.assertLess(np.ptp(patch.mean((0, 1))), 12)                       # no colour cast
        self.assertTrue(service.develop_dark(bytes(1600 * 1200), 1600, 1200))   # pitch black is no error

    def test_a_person_nobody_detected_is_marked(self):
        text = "A person sitting at a desk."
        self.assertEqual(service.honest_caption(text, {"desk"}), "Unsure, no person was detected: " + text)
        self.assertEqual(service.honest_caption(text, {"person"}), text)
        self.assertEqual(service.honest_caption("A manual on a desk.", {}), "A manual on a desk.")

    def test_oculus_is_asked_for_the_fast_look_and_never_twice(self):
        import urllib.request
        from unittest import mock
        asked = []

        def slow(req, timeout=0):
            asked.append(req.full_url)
            raise TimeoutError
        with mock.patch.object(urllib.request, "urlopen", slow):
            self.assertEqual(service._strong(b"x"), (None, "unavailable: oculus timed out"))
        self.assertEqual(len(asked), 1)             # no second look at a busy service
        self.assertIn("profile=fast", asked[0])     # the frame was already brightened

    def test_strong_models_merge_and_caption(self):
        def fake_strong(image, timeout=90.0, yolo_only=False):
            if yolo_only:
                return ({"objects": [{"label": "person", "confidence": 0.81}]}, "ok")
            return ({"objects": [{"label": "cat", "confidence": 0.95, "source": "yolo11x"},
                                 {"label": "keyboard", "confidence": 0.5, "source": "florence2"}],
                     "caption": "A cat lying on a laptop keyboard.", "ms": {"yolo": 900}}, "ok")
        orig = service._strong
        service._strong = fake_strong
        try:
            code, body = self.post("/detect_bayer", bytes(range(256)) * 7500)
        finally:
            service._strong = orig
        self.assertEqual(code, 200)
        self.assertEqual(body["objects"][0], {"label": "cat", "confidence": 0.95})
        self.assertIn({"label": "keyboard", "confidence": 0.5}, body["objects"])
        self.assertEqual(body["caption"], "A cat lying on a laptop keyboard.")
        self.assertIn({"label": "person", "confidence": 0.81}, body["objects"], "zoom crop finds the person")

    def test_strong_models_down_falls_back(self):
        code, body = self.post("/detect_bayer", bytes(range(256)) * 7500)
        self.assertEqual(code, 200)
        self.assertTrue(body["strong_models"].startswith("unavailable"))
        self.assertEqual(body["objects"][0]["label"], "cat")

    def test_front_gbrg_phase_is_accepted(self):
        code, body = self.post("/detect_bayer?w=2320&h=1744&phase=gbrg", b"\x10" * (2320 * 1744))
        self.assertEqual(code, 200, body)
        code, body = self.post("/detect_bayer?w=2320&h=1744&phase=xyz", b"\x10" * (2320 * 1744))
        self.assertEqual(code, 400)

    def test_wrong_size_is_rejected_with_the_sizes(self):
        code, body = self.post("/detect_bayer", b"\x00" * 1000)
        self.assertEqual(code, 400)
        self.assertIn("1920000", body["error"])
        self.assertIn("1000", body["error"])

    def test_only_known_sensor_sizes(self):
        code, body = self.post("/detect_bayer?w=640&h=480", b"\x00" * (640 * 480))
        self.assertEqual(code, 400)
        self.assertIn("unsupported size", body["error"])
        code, _ = self.post("/detect_bayer?w=3264&h=2448", b"\x10" * (3264 * 2448))
        self.assertEqual(code, 200)

    def test_plain_detect_still_works(self):
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (64, 48)).save(buf, format="PNG")
        code, body = self.post("/detect", buf.getvalue())
        self.assertEqual(code, 200)
        self.assertIn("objects", body)

    @unittest.skipUnless(REAL_FRAME.is_file(), "real Lynx frame not on this machine")
    def test_real_lynx_frame_decodes_upright(self):
        raw = REAL_FRAME.read_bytes()
        self.assertEqual(len(raw), 1600 * 1200)
        c1 = service._c1()
        from PIL import Image
        png = c1.lift_bayer_to_png(raw)
        with Image.open(io.BytesIO(png)) as img:
            self.assertEqual(img.size, (1600, 1200))
        names = {n: b for n, b in c1.get_detection_frame_variants(png)}
        with Image.open(io.BytesIO(names["upright_wb"])) as img:
            self.assertEqual(img.size, (1200, 1600))
        code, body = self.post("/detect_bayer", raw)
        self.assertEqual(code, 200)
        if body["dark"]:
            # The fake's "cat" (0.83) comes from one source only: a dark-frame phantom.
            self.assertEqual(body["objects"], [])
        else:
            self.assertEqual(body["objects"][0]["label"], "cat")


if __name__ == "__main__":
    unittest.main()


class DarkFilterTest(unittest.TestCase):
    def test_single_source_phantom_dropped(self):
        kept, dropped = service.dark_filter({"person": 0.78}, {"person": {"fast"}})
        self.assertEqual(kept, {})
        self.assertEqual(dropped, ["person(0.78/1)"])

    def test_two_sources_kept(self):
        kept, _ = service.dark_filter({"person": 0.78}, {"person": {"fast", "strong"}})
        self.assertEqual(kept, {"person": 0.78})

    def test_very_sure_single_source_kept(self):
        kept, _ = service.dark_filter({"tv": 0.93}, {"tv": {"strong"}})
        self.assertEqual(kept, {"tv": 0.93})

    def test_low_confidence_dropped_even_with_agreement(self):
        kept, _ = service.dark_filter({"kite": 0.55}, {"kite": {"fast", "zoom"}})
        self.assertEqual(kept, {})

    def test_unscored_florence_label_kept(self):
        kept, _ = service.dark_filter({"mobile_phone": 0.5}, {"mobile_phone": {"strong"}})
        self.assertEqual(kept, {"mobile_phone": 0.5})
