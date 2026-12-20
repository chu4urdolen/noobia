#!/usr/bin/env python3
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
os.environ["LYNX_SENSES_ROOT"] = str(HERE.parents[1] / "senses")
os.environ.setdefault("NOOBIA_AUTONOMY_DIR", str(HERE.parents[2] / "common" / "autonomy"))
sys.path.insert(0, str(HERE))
import lynx_camera_photo as photo  # noqa: E402


class PhotoTest(unittest.TestCase):
    def run_main(self, look_result, stdin="{}"):
        lines = []
        with mock.patch.object(photo.frame, "look", lambda wait_s, camera="back", intentional=False: look_result), \
                mock.patch("lynx_senses_lib.emit_line",
                           lambda s, p, sn, ev, fields=None, text="", dry_run=False:
                           lines.append((p, sn, ev, dict(fields or {}), text)) or "line"), \
                mock.patch("sys.stdin", io.StringIO(stdin)), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            code = photo.main()
        return code, json.loads(out.getvalue()), lines

    def test_always_dual_camera_even_if_single_requested(self):
        objs = [{"label": "cat", "confidence": 0.91}, {"label": "cell_phone", "confidence": 0.6}]
        calls = []

        def fake_look(wait_s, camera="back", intentional=False):
            calls.append(camera)
            self.assertTrue(intentional)
            return {"ok": True, "camera": camera, "objects": objs,
                    "items": "cat(0.91)/cell_phone(0.60)",
                    "labels": ["cat", "cell_phone"]}

        lines = []
        with mock.patch.object(photo.frame, "look", fake_look), \
                mock.patch("lynx_senses_lib.emit_line",
                           lambda s, p, sn, ev, fields=None, text="", dry_run=False:
                           lines.append((p, sn, ev, dict(fields or {}), text)) or "line"), \
                mock.patch("sys.stdin", io.StringIO(json.dumps({"camera": "back"}))), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out_buf:
            code = photo.main()
        out = json.loads(out_buf.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(out["camera"], "both")
        self.assertEqual(calls[0], "front")
        self.assertIn(calls[1], ("wide", "back"))
        self.assertIn("In front: cat, cell phone", out["you_see"])
        self.assertIn("In back: cat, cell phone", out["you_see"])
        self.assertTrue(out["logged"])
        self.assertEqual(lines[0][0], 0)
        self.assertEqual(lines[0][3]["cause"], "self")     # context only, never a trigger
        self.assertEqual(lines[0][2], "objects.seen")

    def test_schema_has_no_camera_options(self):
        for rel in ("agent_tool/lynx_camera_photo.json", "../local_calls/lynx_camera_photo.json"):
            meta = json.loads((HERE / rel).read_text())
            self.assertEqual(meta["inputSchema"]["properties"], {})
            self.assertFalse(meta["inputSchema"]["additionalProperties"])
            self.assertEqual(meta["timeout"], 150)

    def test_sees_dual_camera_by_default(self):
        objs = [{"label": "person", "confidence": 0.95}]
        code, out, lines = self.run_main({"ok": True, "camera": "front", "objects": objs,
                                          "items": "person(0.95)",
                                          "labels": ["person"]})
        self.assertEqual(code, 0)
        self.assertEqual(out["camera"], "both")
        self.assertIn("In front: person", out["you_see"])
        self.assertTrue(out["logged"])

    def test_failure_is_honest(self):
        code, out, lines = self.run_main({"ok": False, "error": "camera stack not prepared"})
        self.assertEqual(code, 1)
        self.assertFalse(out["ok"])
        self.assertIn("not prepared", out["error"])
        self.assertEqual(lines, [])

    def test_requested_look_returns_caption_and_partial_failure(self):
        def fake_look(wait_s, camera="back", intentional=False):
            self.assertTrue(intentional)
            if camera == "front":
                return {"ok": False, "error": "front sensor unavailable"}
            return {"ok": True, "camera": camera, "objects": [],
                    "caption": "A lamp glows on a desk.", "labels": [], "items": ""}
        with mock.patch.object(photo.frame, "look", fake_look), \
                mock.patch("lynx_senses_lib.emit_line", return_value="line"), \
                mock.patch("sys.stdin", io.StringIO("{}")), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out_buf:
            code = photo.main()
        out = json.loads(out_buf.getvalue())
        self.assertEqual(code, 0)
        self.assertIn("A lamp glows", out["you_see"])
        self.assertIn("front sensor unavailable", out["you_see"])
        self.assertEqual(out["rear"]["caption"], "A lamp glows on a desk.")
        self.assertEqual(out["front"]["error"], "front sensor unavailable")


if __name__ == "__main__":
    unittest.main()
