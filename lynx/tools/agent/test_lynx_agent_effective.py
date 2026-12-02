"""Her agent reads the section 7.3 effective description, falling back to INSTRUCTIONS."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lynx_agent  # noqa: E402


class EffectiveInstructionsTest(unittest.TestCase):
    def test_reads_the_effective_description(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "EFFECTIVE_AGENT.md"
            path.write_text("I am Lynx.\n\n## Life so far\nBanshee woke me up.\n")
            self.assertIn("## Life so far\nBanshee woke me up.", lynx_agent.effective_instructions(path))

    def test_falls_back_when_missing_empty_or_unreadable(self):
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder) / "nope.md"
            self.assertEqual(lynx_agent.effective_instructions(missing), lynx_agent.INSTRUCTIONS)
            empty = Path(folder) / "empty.md"
            empty.write_text("  \n")
            self.assertEqual(lynx_agent.effective_instructions(empty), lynx_agent.INSTRUCTIONS)
            self.assertEqual(lynx_agent.effective_instructions(Path(folder)), lynx_agent.INSTRUCTIONS)  # a directory

    def test_bounded(self):
        with tempfile.TemporaryDirectory() as folder:
            big = Path(folder) / "big.md"
            big.write_text("x" * 50000)
            self.assertEqual(len(lynx_agent.effective_instructions(big)), lynx_agent.EFFECTIVE_MAX_CHARS)


if __name__ == "__main__":
    unittest.main()
