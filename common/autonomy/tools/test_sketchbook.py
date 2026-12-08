import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from tool_registry import ToolRegistry  # noqa: E402

FACE = [{"shape": "circle", "at": [50, 50], "size": 60, "color": "sun", "fill": True},
        {"shape": "ellipse", "at": [40, 42], "size": [6, 9], "color": "ink", "fill": True},
        {"shape": "curve", "points": [[38, 62], [50, 70], [62, 62]], "color": "ink", "width": 2}]


class SketchbookTest(unittest.TestCase):
    """Runs the tool the way a Noob's agent does: through the drop-in registry."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "book"
        tools = Path(tmp.name) / "tools"
        tools.mkdir()
        shutil.copy2(HERE / "sketchbook.py", tools)
        self.addCleanup(os.environ.pop, "NOOBIA_SKETCHBOOK_DIR", None)
        os.environ["NOOBIA_SKETCHBOOK_DIR"] = str(self.dir)
        self.registry = ToolRegistry([tools])

    def do(self, action, **args):
        return self.registry.run("sketchbook", {"action": action, **args})

    def test_the_agent_sees_the_tool(self):
        tool = self.registry.definitions()[0]
        self.assertEqual(tool["name"], "sketchbook")
        self.assertIn("draw", tool["parameters"]["properties"]["action"]["enum"])

    def test_draw_and_look(self):
        r = self.do("draw", shapes=FACE)
        self.assertEqual((r["ok"], r["drawn"], r["shape_count"]), (True, 3, 3))
        rows = r["picture"].split("\n")
        self.assertEqual((len(rows), len(rows[0])), (25, 50))
        self.assertEqual(rows[0], "." * 50)
        self.assertEqual(rows[12][25], "U")          # the middle of the face; sky has the S
        self.assertEqual(rows[10][20], "I")          # the eye covers it
        self.assertEqual(r["letters"]["U"], "sun")
        self.assertEqual(self.do("look")["picture"], r["picture"])

    def test_a_bad_shape_does_not_spoil_the_good_ones(self):
        r = self.do("draw", shapes=[FACE[0], {"shape": "circle", "at": [1, 1], "size": 5, "color": "purple"},
                                    {"shape": "line", "points": [[1, 1]], "color": "ink"}])
        self.assertEqual(r["drawn"], 1)
        self.assertIn("yours are ink, sky", r["problems"][0])
        self.assertIn("needs 2 to 60 points", r["problems"][1])

    def test_undo_last_and_by_number(self):
        self.do("draw", shapes=FACE)
        self.assertEqual(self.do("undo")["shape_count"], 2)
        r = self.do("undo", number=1)
        self.assertIn("sun filled circle", r["removed"][0])
        self.assertIn("ellipse", r["shapes"][0])
        self.assertFalse(self.do("undo", number=9)["ok"])
        self.assertFalse(self.do("undo", number=True)["ok"])

    def test_own_colors(self):
        r = self.do("colors", colors={"Dusk": "#5b4b8a", "ember": "#e8613c"}, paper="#101018")
        self.assertEqual(r["colors"], {"dusk": "#5b4b8a", "ember": "#e8613c"})
        self.do("draw", shapes=[{"shape": "box", "at": [50, 50], "size": [20, 10], "color": "dusk"}])
        self.assertIn("already uses dusk", self.do("colors", colors={"ember": "#e8613c"})["error"])
        self.assertFalse(self.do("colors", colors={"x": "red\"/><script>"})["ok"])
        self.assertFalse(self.do("colors", colors={f"c{i}": "#000000" for i in range(7)})["ok"])

    def test_same_first_letter_gets_different_letters(self):
        self.do("colors", colors={"sun": "#f4b942", "sky": "#4a90d9", "s": "#000000"})
        self.assertEqual(len(self.do("look")["letters"]), 3)

    def test_finish_is_private_until_shown(self):
        self.do("draw", shapes=FACE)
        r = self.do("finish", title="A round friend")
        self.assertEqual((r["page"], r["others_can_see_it"]), (1, False))
        self.assertFalse((self.dir / "shown" / "001.svg").exists())
        self.assertEqual(self.do("look")["shape_count"], 0)
        self.assertEqual(self.do("look", number=1)["title"], "A round friend")
        self.assertTrue(self.do("show", number=1)["others_can_see_it"])
        root = ET.parse(self.dir / "shown" / "001.svg").getroot()
        self.assertEqual(len(root.find("{http://www.w3.org/2000/svg}g")), 3)
        self.do("hide", number=1)
        self.assertFalse((self.dir / "shown" / "001.svg").exists())
        self.assertEqual(self.do("book")["pages"][0]["title"], "A round friend")

    def test_empty_page_or_no_title_cannot_be_finished(self):
        self.assertFalse(self.do("finish", title="Nothing")["ok"])
        self.do("draw", shapes=FACE)
        self.assertFalse(self.do("finish", title="  ")["ok"])
        self.assertEqual(self.do("look")["shape_count"], 3)

    def test_a_full_page_is_quick_and_fits_in_one_answer(self):
        wavy = {"shape": "curve", "points": [[i * 100 / 59, 50 + (i % 5) * 9] for i in range(60)], "color": "sky"}
        for _ in range(7):
            self.do("draw", shapes=[wavy] * 40)
        start = time.monotonic()
        r = self.do("draw", shapes=[wavy] * 20)
        self.assertEqual(r["shape_count"], 300)
        self.assertLess(len(json.dumps(r, ensure_ascii=False).encode()), 16384)
        print(f"full page: {time.monotonic() - start:.1f} s")
        self.assertIn("holds 300", self.do("draw", shapes=[wavy])["error"])

    def test_popup_published_on_draw_finish_and_show(self):
        disp = self.dir / "disp"
        disp.mkdir(parents=True, exist_ok=True)
        old_env = os.environ.get("NOOBIA_SKETCHBOOK_DISPLAY_DIR")
        os.environ["NOOBIA_SKETCHBOOK_DISPLAY_DIR"] = str(disp)
        try:
            r1 = self.do("draw", shapes=FACE)
            self.assertTrue(r1["ok"])
            self.assertEqual(r1.get("shown_on_screen_s"), 30)
            ppm = (disp / "sketchbook_popup.ppm").read_bytes()
            self.assertTrue(ppm.startswith(b"P6\n200 200\n255\n"))
            self.assertEqual(len(ppm), len(b"P6\n200 200\n255\n") + 200 * 200 * 3)
            meta = (disp / "sketchbook_popup.meta").read_text().splitlines()
            self.assertGreaterEqual(int(meta[0]), int(time.time()) + 25)
            self.assertEqual(meta[1], "Drawing...")

            r_open = self.do("show")
            self.assertTrue(r_open["ok"])
            self.assertTrue(r_open["open_page"])
            self.assertEqual(r_open.get("shown_on_screen_s"), 30)
            self.assertEqual((disp / "sketchbook_popup.meta").read_text().splitlines()[1], "Current sketch")

            r2 = self.do("finish", title="Smiling Moon")
            self.assertTrue(r2["ok"])
            self.assertEqual(r2.get("shown_on_screen_s"), 30)
            self.assertEqual((disp / "sketchbook_popup.meta").read_text().splitlines()[1], "Smiling Moon")

            # Empty open page cannot be shown without a number
            self.assertFalse(self.do("show")["ok"])

            # Showing finished page 1 publishes it with its title
            r3 = self.do("show", number=1)
            self.assertTrue(r3["ok"])
            self.assertTrue(r3["others_can_see_it"])
            self.assertEqual(r3.get("shown_on_screen_s"), 30)
            self.assertEqual((disp / "sketchbook_popup.meta").read_text().splitlines()[1], "Smiling Moon")
        finally:
            if old_env is None:
                os.environ.pop("NOOBIA_SKETCHBOOK_DISPLAY_DIR", None)
            else:
                os.environ["NOOBIA_SKETCHBOOK_DISPLAY_DIR"] = old_env


if __name__ == "__main__":
    unittest.main()
