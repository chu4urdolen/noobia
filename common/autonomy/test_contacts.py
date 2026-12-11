"""The contact book's Pronouns column: stated pronouns only, empty when not stated (Tom, 2026-12-12)."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import contacts  # noqa: E402

BOOK = """| Inhabitant | Pronouns | Who and where | Current contact route | Agent instructions | Address | Probe ports | Finished |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Gwyn App Nub | he/him | Huntsman | launch | — | Nexus | — | yes |
| Argus | — | Historian | page chat | — | 192.168.100.105 | 22 | yes |

| Machine | Address | Probe ports | What it is |
| --- | --- | --- | --- |
| Nexus | 192.168.100.106 | 112 | the big computer |
"""


class PronounsTest(unittest.TestCase):
    def test_stated_and_unstated(self):
        with tempfile.NamedTemporaryFile("w", suffix=".md") as f:
            f.write(BOOK); f.flush()
            people = {e["name"]: e for e in contacts.read(Path(f.name))["inhabitants"]}
        self.assertEqual(people["Gwyn App Nub"]["pronouns"], "he/him")
        self.assertEqual(people["Argus"]["pronouns"], "")
        self.assertEqual(people["Gwyn App Nub"]["ip"], "192.168.100.106")

    def test_real_book_names_gwyn_he_him(self):
        self.assertEqual(contacts.get("Gwyn App Nub")["pronouns"], "he/him")


if __name__ == "__main__":
    unittest.main()
