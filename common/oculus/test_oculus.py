"""Tests for Oculus quality checks, low-light enhancement, comparison, agreement, and HTTP API."""
from __future__ import annotations

import base64
import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import cv2
import numpy as np

from common.oculus import SCHEMA_VERSION
from common.oculus.orchestrator import _compute_agreement, format_text_report
from common.oculus.quality import (
    ImageInputError,
    compare_image_frames,
    enhance_clahe_gamma,
    load_image_bgr,
    measure_quality,
)
from common.oculus.service import OculusHandler


class TestOculusCore(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="oculus-test-")
        # Bright textured test image
        img = np.full((240, 320, 3), 120, dtype=np.uint8)
        cv2.rectangle(img, (40, 40), (140, 140), (220, 180, 60), -1)
        cv2.circle(img, (220, 120), 40, (40, 200, 200), 3)
        self.bright_path = Path(self.tmp.name) / "bright.jpg"
        cv2.imwrite(str(self.bright_path), img)

        # Dark low-light test image
        dark = (img.astype(np.float32) * 0.18).astype(np.uint8)
        self.dark_path = Path(self.tmp.name) / "dark.jpg"
        cv2.imwrite(str(self.dark_path), dark)

        # Shifted / changed image
        moved = np.full((240, 320, 3), 120, dtype=np.uint8)
        cv2.rectangle(moved, (100, 60), (200, 160), (220, 180, 60), -1)
        self.moved_path = Path(self.tmp.name) / "moved.jpg"
        cv2.imwrite(str(self.moved_path), moved)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_quality_and_auto_profile(self) -> None:
        bright_img, _ = load_image_bgr(self.bright_path)
        qb = measure_quality(bright_img)
        self.assertEqual(qb["illumination"], "normal")
        self.assertEqual(qb["recommended_profile"], "fast")

        dark_img, _ = load_image_bgr(self.dark_path)
        qd = measure_quality(dark_img)
        self.assertIn(qd["illumination"], ("dark", "low"))
        self.assertEqual(qd["recommended_profile"], "night")

        # Enhancement raises mean brightness without mutating original
        orig_mean = float(dark_img.mean())
        enh, meta = enhance_clahe_gamma(dark_img, qd["mean_brightness"])
        self.assertGreater(float(enh.mean()), orig_mean)
        self.assertEqual(float(dark_img.mean()), orig_mean)
        self.assertEqual(meta["name"], "clahe_gamma")

    def test_frame_comparison(self) -> None:
        a, _ = load_image_bgr(self.bright_path)
        b, _ = load_image_bgr(self.moved_path)
        diff = compare_image_frames(a, b)
        self.assertGreater(diff["normalized_changed_pixel_fraction"], 0.05)

    def test_agreement_preserves_models(self) -> None:
        dets = [
            {"label": "laptop", "bbox": [0.2, 0.2, 0.7, 0.7], "source_model": "yolo11x", "raw_score": 0.91, "input_variant": "original"},
            {"label": "laptop", "bbox": [0.21, 0.2, 0.71, 0.7], "source_model": "florence2", "raw_score": 0.5, "input_variant": "original"},
            {"label": "cable", "bbox": [0.1, 0.8, 0.3, 0.9], "source_model": "florence2", "raw_score": 0.5, "input_variant": "clahe_gamma"},
        ]
        ag = _compute_agreement(dets)
        self.assertEqual(len(ag["high_agreement"]), 1)
        self.assertEqual(ag["high_agreement"][0]["label"], "laptop")
        self.assertEqual(len(ag["disagreement_or_single_model"]), 1)
        self.assertEqual(ag["disagreement_or_single_model"][0]["label"], "cable")

    def test_http_quality_endpoint(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), OculusHandler)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            payload = json.dumps({
                "image_b64": base64.b64encode(self.dark_path.read_bytes()).decode("ascii"),
                "format": "jpg",
            }).encode("utf-8")
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/quality",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as r:
                body = json.loads(r.read().decode("utf-8"))
            self.assertEqual(body["quality"]["recommended_profile"], "night")
        finally:
            server.shutdown()
            server.server_close()

    def test_missing_image_raises(self) -> None:
        with self.assertRaises(ImageInputError):
            load_image_bgr(Path(self.tmp.name) / "nope.jpg")


if __name__ == "__main__":
    unittest.main()
