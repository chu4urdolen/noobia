#!/usr/bin/env python3
"""Unit tests for word-wrapping in common/neo/tools/iris-gif-oled."""

from __future__ import annotations

import importlib.machinery
import importlib.util
from pathlib import Path
import subprocess
import sys
import unittest

from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "common/neo/tools/iris-gif-oled"


def _load_module():
    loader = importlib.machinery.SourceFileLoader("iris_gif_oled", str(SCRIPT))
    spec = importlib.util.spec_from_loader("iris_gif_oled", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class IrisGifOledWrapTest(unittest.TestCase):
    def test_wrap_text_fits_within_128px_width(self):
        mod = _load_module()
        img = Image.new("1", (128, 128), 0)
        painter = ImageDraw.Draw(img)
        max_w = 128 - 4 - 2  # default text_x=4, 2px right margin
        long_phrase = "Grey static hums on a silver wire, a green breath counts through my glass eye."
        wrapped = mod.wrap_text(painter, long_phrase, max_w)
        lines = wrapped.splitlines()
        self.assertGreater(len(lines), 1)
        for line in lines:
            self.assertLessEqual(painter.textlength(line), max_w, f"line too wide: {line!r}")
        self.assertEqual(" ".join(lines), long_phrase)

    def test_wrap_text_breaks_long_unspaced_token_and_keeps_newlines(self):
        mod = _load_module()
        img = Image.new("1", (128, 128), 0)
        painter = ImageDraw.Draw(img)
        max_w = 122
        token = "A" * 45
        wrapped = mod.wrap_text(painter, f"hi\n{token}", max_w)
        lines = wrapped.splitlines()
        self.assertEqual(lines[0], "hi")
        self.assertGreater(len(lines), 2)
        for line in lines:
            self.assertLessEqual(painter.textlength(line), max_w)
        self.assertEqual("".join(lines[1:]), token)

    def test_cli_dry_run_wraps_long_text_with_more_white_pixels(self):
        long_phrase = "Hello Iris! This long diary line should wrap neatly across the 128x128 OLED screen."
        res = subprocess.run(
            [sys.executable, str(SCRIPT), "--dry-run", "--text", long_phrase],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("dry run: no I2C writes sent", res.stdout)
        # Verify white pixel count is significantly larger than a single clipped 20-char line (~300px)
        import re
        m = re.search(r"white=(\d+)", res.stderr)
        self.assertIsNotNone(m, res.stderr)
        self.assertGreater(int(m.group(1)), 500)


if __name__ == "__main__":
    unittest.main()
