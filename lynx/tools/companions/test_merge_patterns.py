import json
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import merge_patterns as mp  # noqa: E402


class MergeTest(unittest.TestCase):
    def test_merge_keeps_old_and_order(self):
        with tempfile.TemporaryDirectory() as d:
            store = Path(d, "patterns.json")
            old = {"version": 1, "store_capacity": 200, "active_capacity": 100,
                   "store": [{"id": "touch-tap", "hits": 41}, {"id": "bells-rang", "hits": 2}], "archive": [{"id": "x"}]}
            store.write_text(json.dumps(old))
            self.assertEqual(mp.main(["--store", str(store), "--add", str(HERE / "patterns-companions.json")]), 0)
            new = json.loads(store.read_text())
            self.assertEqual([p["id"] for p in new["store"]], ["touch-tap", "bells-rang", "body-key-press", "body-key-hold", "windows-seen"])
            self.assertEqual(new["store"][0], {"id": "touch-tap", "hits": 41})
            self.assertEqual(new["archive"], [{"id": "x"}])
            self.assertEqual(len(list(Path(d).glob("patterns.json.bak-companions-*"))), 1)
            # running it again adds nothing
            self.assertEqual(mp.main(["--store", str(store), "--add", str(HERE / "patterns-companions.json")]), 0)
            self.assertEqual(len(json.loads(store.read_text())["store"]), 5)

    def test_capacity(self):
        with self.assertRaises(ValueError):
            mp.merge({"store_capacity": 1, "store": [{"id": "a"}]}, [{"id": "b"}])


if __name__ == "__main__":
    unittest.main()
