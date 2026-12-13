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

    def test_default_still_uses_captioner_first(self):
        with patch.object(iris_tools, "_post_jpeg", return_value={"caption": "a cat", "objects": []}) as post:
            result = iris_tools._describe(b"jpeg", 40)
        self.assertEqual(result["caption"], "a cat")
        self.assertEqual(post.call_args.args[0], iris_tools.ANALYZE_URL)


if __name__ == "__main__":
    unittest.main()
