"""Shared instructions: parts written once, outputs assembled and kept in sync."""
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build  # noqa: E402


class BuildTest(unittest.TestCase):
    def test_outputs_are_up_to_date(self):
        root = HERE.parents[1]
        for name, spec in build.bundles().items():
            self.assertEqual((root / spec["output"]).read_text(), build.assemble(name),
                             f"{spec['output']} is stale or hand-edited: edit the parts, then run noobia-instructions build")

    def test_every_part_is_used_and_exists(self):
        used = {p for spec in build.bundles().values() for p in spec["parts"]}
        on_disk = {p.stem for p in (HERE / "parts").glob("*.md")}
        self.assertEqual(used, on_disk)

    def test_every_noob_is_a_subset_of_the_coder_bundle(self):
        b = build.bundles()
        self.assertTrue(set(b["every-noob"]["parts"]) <= set(b["nexus-coder"]["parts"]))
        self.assertNotIn("76-git", b["every-noob"]["parts"])


if __name__ == "__main__":
    unittest.main()
