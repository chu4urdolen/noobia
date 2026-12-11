"""Offline checks for a packet manifest before any network transfer."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from pinned_sync import read_manifest


class ManifestTest(unittest.TestCase):
    def test_exact_hash_and_mode(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "common" / "item.py"
            source.parent.mkdir()
            source.write_bytes(b"print('hello')\n")
            source.chmod(0o644)
            entry = {"path": "common/item.py", "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                     "mode": "0644"}
            manifest = root / "packet.json"
            manifest.write_text(json.dumps({"packet": "watcher-1.1", "files": [entry]}))
            packet, files, digest = read_manifest(manifest, root)
            self.assertEqual((packet, files), ("watcher-1.1", [entry]))
            self.assertEqual(len(digest), 64)
            source.write_bytes(b"changed\n")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                read_manifest(manifest, root)

    def test_rejects_escape_and_duplicates(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "common" / "item"
            source.parent.mkdir()
            source.write_bytes(b"a")
            source.chmod(0o644)
            entry = {"path": "common/item", "sha256": hashlib.sha256(b"a").hexdigest(),
                     "mode": "0644"}
            manifest = root / "packet.json"
            for bad in ("../common/item", "/noobia/common/item", "common/../item", "private/item"):
                manifest.write_text(json.dumps({"packet": "test", "files": [entry | {"path": bad}]}))
                with self.assertRaises(ValueError):
                    read_manifest(manifest, root)
            manifest.write_text(json.dumps({"packet": "test", "files": [entry, entry]}))
            with self.assertRaisesRegex(ValueError, "duplicate"):
                read_manifest(manifest, root)


if __name__ == "__main__":
    unittest.main()
