import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tool_limits  # noqa: E402

SCHEMA = {"type": "object", "properties": {
    "text": {"type": "string", "minLength": 1, "maxLength": 8000, "description": "words to say"},
    "seconds": {"type": "integer", "minimum": 1, "maximum": 30},
    "colours": {"type": "array", "maxItems": 5, "items": {"type": "string", "maxLength": 7}}}}


def fake_catalogs():
    yield "rose/calls/x.json", "x_speech", "Speak. It can only use the local voice. Fast.", SCHEMA


class ToolLimitsTest(unittest.TestCase):
    def rows(self):
        with patch.object(tool_limits, "catalogs", fake_catalogs):
            return tool_limits.scan(labels={})

    def test_bounds_and_sentences_are_found(self):
        keys = {r["key"] for r in self.rows()}
        self.assertIn("rose/calls/x.json:x_speech:args.text.maxLength", keys)
        self.assertIn("rose/calls/x.json:x_speech:args.seconds.maximum", keys)
        self.assertIn("rose/calls/x.json:x_speech:args.colours.maxItems", keys)
        self.assertIn("rose/calls/x.json:x_speech:description#1", keys)       # "only"
        self.assertNotIn("rose/calls/x.json:x_speech:description#2", keys)    # "Fast." has no limit
        self.assertNotIn("rose/calls/x.json:x_speech:args.seconds.minimum", keys)  # starting at 1 is no limit

    def test_spoken_text_bounds_are_principle_11_suspects_first(self):
        first = tool_limits.todo(self.rows())[0]
        self.assertTrue(first["principle_11_suspect"])
        self.assertTrue(first["key"].endswith("args.text.maxLength"))

    def test_label_needs_a_kind_and_a_reason_and_notices_a_change(self):
        rows = self.rows()
        key = "rose/calls/x.json:x_speech:args.seconds.maximum"
        with self.assertRaisesRegex(ValueError, "kind must be"):
            tool_limits.label(key, "because", "x", "Gwyn", labels={}, rows=rows)
        with self.assertRaisesRegex(ValueError, "reason"):
            tool_limits.label(key, "setting", " ", "Gwyn", labels={}, rows=rows)
        labels = tool_limits.label(key, "setting", "keeps the light show short", "Gwyn", labels={}, rows=rows)
        self.assertEqual(tool_limits.stale(rows, labels), [])
        for r in rows:
            if r["key"] == key:
                r["value"] = 60
        self.assertIn("value changed", tool_limits.stale(rows, labels)[0]["why"])
        self.assertIn("no longer", tool_limits.stale([], labels)[0]["why"])

    def test_real_catalogs_scan_without_error(self):
        rows = tool_limits.scan(labels={})
        self.assertTrue(rows)
        json.dumps(rows)


if __name__ == "__main__":
    unittest.main()
