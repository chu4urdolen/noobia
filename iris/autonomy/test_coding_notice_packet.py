#!/usr/bin/env python3
"""Offline rehearsal for iris-coding-notice-v1 (#1616 part 2)."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "common" / "autonomy"))
sys.path.insert(0, str(REPO / "common" / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_coding_notice_packet
import packet_apply
from ranker import Ranker
from sense import parse_line


class CodingNoticePacketTest(unittest.TestCase):
    def test_install_emit_match_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "neo"
            stage = build_coding_notice_packet.build(out=Path(tmp) / "stage")
            state = Path(tmp) / "packet-apply-coding-notice"

            # Pre-existing files on Neo (simulating iris-harness-v1 before this packet)
            old_client = root / "home/iris/noobia/autonomy/dushich_client.py"
            old_patterns = root / "home/iris/iris-noobia/autonomy/patterns.json"
            old_client.parent.mkdir(parents=True, exist_ok=True)
            old_patterns.parent.mkdir(parents=True, exist_ok=True)
            old_client.write_text("# old dushich_client\n", encoding="utf-8")
            old_patterns.write_text('{"store": []}\n', encoding="utf-8")

            res = packet_apply.install((stage / "MANIFEST.json").read_bytes(), stage, root, state)
            self.assertTrue(res["ok"])
            self.assertEqual(res["packet"], "iris-coding-notice-v1")

            # Import the installed dushich_client and emit a coding.done notice into a fake senses.log
            spec = importlib.util.spec_from_file_location("installed_dushich_client", old_client)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            self.assertGreater(mod.WATCH_TIMEOUT_S, 3600)

            senses_log = root / "home/iris/iris-noobia/autonomy/senses.log"
            mod.emit_coding_done(
                "2d47f3ee110e", "done", "Built breathing.hex", ["breathing.hex"],
                kind="vm", timing={"run_s": 55.0}, view_path=senses_log,
            )
            lines = senses_log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            self.assertTrue(lines[0].startswith("noobia-sense: NOOBIA P35 dushich coding.done "))

            # Feed that exact line (stripped of view tag, as autonomyd does) through installed patterns.json
            installed_patterns = json.loads(old_patterns.read_text(encoding="utf-8"))["store"]
            ranker = Ranker(installed_patterns)
            parsed = parse_line(lines[0].split("noobia-sense: ", 1)[1])
            out = ranker.process([parsed], 1.0)
            self.assertEqual(len(out["messages"]), 1)
            self.assertIn("2d47f3ee110e", out["messages"][0])
            self.assertIn("Built breathing.hex", out["messages"][0])

            # Rollback restores prior files byte-for-byte
            rb = packet_apply.rollback("iris-coding-notice-v1", root, state)
            self.assertTrue(rb["ok"])
            self.assertEqual(old_client.read_text(encoding="utf-8"), "# old dushich_client\n")
            self.assertEqual(old_patterns.read_text(encoding="utf-8"), '{"store": []}\n')


if __name__ == "__main__":
    unittest.main()
