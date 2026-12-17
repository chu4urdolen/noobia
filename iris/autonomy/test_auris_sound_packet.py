#!/usr/bin/env python3
"""Offline rehearsal for iris-auris-sound-v1 (Auris general sound analysis drop-in)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "common" / "autonomy"))
sys.path.insert(0, str(REPO / "common" / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_auris_sound_packet
import packet_apply
from tool_registry import ToolRegistry


class AurisSoundPacketTest(unittest.TestCase):
    def test_install_discover_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "neo"
            stage = build_auris_sound_packet.build(out=Path(tmp) / "stage")
            state = Path(tmp) / "packet-apply-auris-sound"
            tools_dir = root / "var/lib/noobia/tools"
            tools_dir.mkdir(parents=True, exist_ok=True)

            self.assertNotIn("auris_sound", [d["name"] for d in ToolRegistry([tools_dir]).definitions()])

            res = packet_apply.install((stage / "MANIFEST.json").read_bytes(), stage, root, state)
            self.assertTrue(res["ok"])
            self.assertEqual(res["files"], {"var/lib/noobia/tools/auris_sound.py": "created"})

            defs = {d["name"]: d for d in ToolRegistry([tools_dir]).definitions()}
            self.assertIn("auris_sound", defs)
            self.assertEqual(
                defs["auris_sound"]["parameters"]["properties"]["action"]["enum"],
                ["analyse", "compare", "health"],
            )

            rb = packet_apply.rollback("iris-auris-sound-v1", root, state)
            self.assertTrue(rb["ok"])
            self.assertFalse((tools_dir / "auris_sound.py").exists())


if __name__ == "__main__":
    unittest.main()
