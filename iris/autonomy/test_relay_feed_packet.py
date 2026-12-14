"""Tests for Iris's relay->autonomy feed install packet builder."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "common" / "tools"))

import build_relay_feed_packet as pfp  # noqa: E402
from packet_apply import load_manifest  # noqa: E402


class RelayFeedPacketTest(unittest.TestCase):
    def test_stage_manifest_is_valid_and_pinned(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = pfp.build(Path(tmp))
            self.assertTrue(stage.name.startswith("iris-relay-feed-v1-"))
            manifest_raw = (stage / "MANIFEST.json").read_bytes()
            manifest = json.loads(manifest_raw.decode())
            self.assertEqual(manifest["packet"], "iris-relay-feed-v1")
            # packet_apply must accept the manifest
            loaded = load_manifest(manifest_raw)
            self.assertEqual(len(loaded["files"]), 6)
            # stage folder digest must match the manifest sha (pinned_sync convention)
            digest = hashlib.sha256(manifest_raw).hexdigest()
            self.assertEqual(stage.name, f'{manifest["packet"]}-{digest[:12]}')
            # every staged file exists, hash+mode match, and the relay carries feed/sweep
            for entry in manifest["files"]:
                target = stage / entry["path"]
                self.assertTrue(target.is_file(), entry["path"])
                self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), entry["sha256"])
                self.assertEqual(oct(target.stat().st_mode & 0o777), "0o" + entry["mode"][1:])
            relay_src = (stage / "home/iris/iris-senses-relay.py").read_text(encoding="utf-8")
            self.assertIn("def feed(", relay_src)
            self.assertIn("def sweep(", relay_src)
            self.assertIn("sub.add_parser(\"feed\")", relay_src)
            self.assertIn("sub.add_parser(\"sweep\")", relay_src)
            self.assertTrue((stage / "home/iris/noobia/iris_readers.py").is_file())
            self.assertTrue((stage / "var/lib/noobia/iris/tool-runtime/iris_tools.py").is_file())
            patterns = json.loads((stage / "home/iris/iris-noobia/autonomy/patterns.json").read_text())
            self.assertIn("iris-neo-log-alert", {p["id"] for p in patterns["store"]})

    def test_service_and_timer_reference_feed(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = pfp.build(Path(tmp))
            service = (stage / "home/iris/.config/systemd/user/iris-relay-feed.service").read_text()
            timer = (stage / "home/iris/.config/systemd/user/iris-relay-feed.timer").read_text()
            self.assertIn("relay.py --db /home/iris/iris-senses.sqlite3 feed", service)
            self.assertIn("--disable-file /home/iris/iris-noobia/autonomy/disable", service)
            self.assertIn("ConditionPathExists=!/home/iris/iris-noobia/autonomy/disable", service)
            self.assertIn("Unit=iris-relay-feed.service", timer)
            self.assertIn("OnUnitActiveSec=30s", timer)
            self.assertNotIn("Persistent=", timer)


if __name__ == "__main__":
    unittest.main()
