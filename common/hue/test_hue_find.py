import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hue_find  # noqa: E402

CONF = "# ours\nHUE_BRIDGE_IP=10.0.0.4\nHUE_USERNAME=secret=with=equals\nHUE_TARGET=lights/1/state\nHUE_BRIDGE_ID=ABC\n"


class Find(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.conf = Path(folder.name) / "hue.conf"
        self.conf.write_text(CONF)
        self.conf.chmod(0o600)

    def check(self, homes, searched="10.0.0.9"):
        self.searches = []
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            code = hue_find.check([self.conf], look=homes.get, search=lambda i, near: self.searches.append(i) or searched)
        self.assertNotIn("secret", said.getvalue())
        return code

    def test_in_its_place_nothing_is_searched_or_written(self):
        before = self.conf.stat().st_mtime_ns
        self.assertEqual((self.check({"10.0.0.4": "ABC"}), self.searches, self.conf.stat().st_mtime_ns), (0, [], before))

    def test_moved_or_another_device_at_the_old_address_only_the_address_changes(self):
        for homes in ({}, {"10.0.0.4": "SOMEBODY ELSE"}):
            self.conf.write_text(CONF)
            self.assertEqual(self.check(homes), 0)
            self.assertEqual(self.conf.read_text(), CONF.replace("10.0.0.4", "10.0.0.9"))
            self.assertEqual(self.conf.stat().st_mode & 0o777, 0o600)

    def test_bridge_off_changes_nothing(self):
        self.assertEqual(self.check({}, searched=None), 1)
        self.assertEqual(self.conf.read_text(), CONF)


if __name__ == "__main__":
    unittest.main()
