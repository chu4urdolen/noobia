"""Offline checks for Iris's fast object detection choice."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import iris_tools


class IrisLookFastTest(unittest.TestCase):
    def test_fast_look_calls_only_the_cpu_detector(self):
        calls = []

        def fake_post(url, jpeg, timeout):
            calls.append(url)
            return {"objects": [{"label": "cat", "confidence": 0.618}]}

        with tempfile.TemporaryDirectory() as folder, \
             patch.object(iris_tools, "transport", return_value="broker"), \
             patch.object(iris_tools, "_broker_call", return_value="OK value=1 detail=/captured/cam.jpg"), \
             patch.object(iris_tools, "_read_sd_file", return_value=b"\xff\xd8mock-jpeg"), \
             patch.object(iris_tools, "_post_jpeg", side_effect=fake_post), \
             patch.object(iris_tools, "LOOK_DIR", Path(folder)):
            result = json.loads(iris_tools._look({"fast": True}))

        self.assertTrue(result["ok"])
        self.assertEqual(result["objects"], [{"label": "cat", "confidence": 0.62}])
        self.assertEqual(result["seen"], "cat")
        self.assertEqual(calls, [iris_tools.VISION_URL])

    def test_empty_fast_result_does_not_invent_an_object(self):
        with patch.object(iris_tools, "_post_jpeg", return_value={"objects": []}) as post:
            result = iris_tools._describe(b"jpeg", 5, fast=True)
        self.assertEqual(result["objects"], [])
        self.assertNotIn("caption", result)
        self.assertEqual(post.call_args.args[0], iris_tools.VISION_URL)

    def test_default_uses_oculus_first(self):
        oculus_payload = {
            "profile": "auto",
            "detections": [{"label": "cat", "raw_score": 0.876}],
            "scene_description": {"caption": "a cat on a desk"},
            "quality": {"sharpness": 0.9},
            "agreement": {"summary": ["cat"]},
        }
        with patch.object(iris_tools, "_post_jpeg", return_value=oculus_payload) as post:
            result = iris_tools._describe(b"jpeg", 40)
        self.assertEqual(result["caption"], "a cat on a desk")
        self.assertEqual(result["objects"], [{"label": "cat", "confidence": 0.88}])
        self.assertEqual(result["described_by"], iris_tools.OCULUS_URL)
        self.assertEqual(post.call_args.args[0], iris_tools.OCULUS_URL)

    def test_default_falls_back_to_captioner_when_oculus_fails(self):
        calls = []

        def fake_post(url, jpeg, timeout):
            calls.append(url)
            if url == iris_tools.OCULUS_URL:
                raise OSError("oculus unreachable")
            return {"caption": "a cat", "objects": []}

        with patch.object(iris_tools, "_post_jpeg", side_effect=fake_post):
            result = iris_tools._describe(b"jpeg", 70)
        self.assertEqual(result["caption"], "a cat")
        self.assertEqual(result["described_by"], iris_tools.ANALYZE_URL)
        self.assertEqual(calls, [iris_tools.OCULUS_URL, iris_tools.ANALYZE_URL])


if __name__ == "__main__":
    unittest.main()
