from datetime import datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import argus_wish_nudge as nudge  # noqa: E402


class Nudge(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        for name, file in (("STATE", "state/sent.json"), ("OFF", "off")):
            patch = mock.patch.object(nudge, name, Path(box.name) / file)
            patch.start()
            self.addCleanup(patch.stop)

    def test_once_an_evening_and_again_only_if_he_was_not_reached(self):
        got = []

        def asleep(text):
            raise LookupError("Argus has no open conversation")
        self.assertFalse(nudge.nudge(datetime(2026, 12, 19, 18, 0), asleep)["sent"])
        self.assertTrue(nudge.nudge(datetime(2026, 12, 19, 18, 15), got.append)["sent"])
        self.assertFalse(nudge.nudge(datetime(2026, 12, 19, 18, 30), got.append)["sent"])
        self.assertTrue(nudge.nudge(datetime(2026, 12, 20, 18, 0), got.append)["sent"])
        self.assertEqual([("Sunday" in text) for text in got], [False, True])

    def test_the_switch(self):
        nudge.OFF.touch()
        self.assertFalse(nudge.nudge(datetime(2026, 12, 19, 18, 0), self.fail)["sent"])


if __name__ == "__main__":
    unittest.main()
