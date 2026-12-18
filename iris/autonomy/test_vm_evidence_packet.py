#!/usr/bin/env python3
"""Offline rehearsal for iris-vm-evidence-v1 (safe VM-sequence runner + casebook evidence tools)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "common" / "autonomy"))
sys.path.insert(0, str(REPO / "common" / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_vm_evidence_packet
import packet_apply
from tool_registry import ToolRegistry


class VmEvidencePacketTest(unittest.TestCase):
    def test_install_discover_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "neo"
            stage = build_vm_evidence_packet.build(out=Path(tmp) / "stage")
            state = Path(tmp) / "packet-apply-vm-evidence"
            tools_dir = root / "var/lib/noobia/tools"
            runtime_dir = root / "var/lib/noobia/iris/tool-runtime"
            tools_dir.mkdir(parents=True, exist_ok=True)
            runtime_dir.mkdir(parents=True, exist_ok=True)

            # Simulate prior Neo tool-runtime files so rollback restoration is proven.
            prior_py = b"# prior iris_tools.py\n"
            prior_json = b"[]\n"
            (runtime_dir / "iris_tools.py").write_bytes(prior_py)
            (runtime_dir / "iris_tools.json").write_bytes(prior_json)

            before = [d["name"] for d in ToolRegistry([tools_dir]).definitions()]
            for name in ("iris_vm_sequence", "iris_evidence_add", "iris_evidence_list", "iris_evidence_update"):
                self.assertNotIn(name, before)

            res = packet_apply.install((stage / "MANIFEST.json").read_bytes(), stage, root, state)
            self.assertTrue(res["ok"])
            self.assertEqual(res["files"]["var/lib/noobia/tools/iris_vm_sequence.py"], "created")
            self.assertEqual(res["files"]["var/lib/noobia/iris/tool-runtime/iris_tools.py"], "replaced")
            self.assertEqual(res["files"]["var/lib/noobia/iris/tool-runtime/iris_tools.json"], "replaced")

            defs = {d["name"]: d for d in ToolRegistry([tools_dir]).definitions()}
            for name in ("iris_vm_sequence", "iris_evidence_add", "iris_evidence_list", "iris_evidence_update"):
                self.assertIn(name, defs)
            self.assertEqual(
                defs["iris_vm_sequence"]["parameters"]["properties"]["action"]["enum"],
                ["validate", "status", "run", "stop", "restore"],
            )

            rb = packet_apply.rollback("iris-vm-evidence-v1", root, state)
            self.assertTrue(rb["ok"])
            self.assertEqual((runtime_dir / "iris_tools.py").read_bytes(), prior_py)
            self.assertEqual((runtime_dir / "iris_tools.json").read_bytes(), prior_json)
            self.assertFalse((tools_dir / "iris_vm_sequence.py").exists())
            for name in ("iris_evidence_add", "iris_evidence_list", "iris_evidence_update"):
                self.assertFalse((tools_dir / f"{name}.json").exists())
                self.assertFalse((tools_dir / f"{name}.sh").exists())


if __name__ == "__main__":
    unittest.main()
