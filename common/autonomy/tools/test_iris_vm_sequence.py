#!/usr/bin/env python3
"""Unit tests for common/autonomy/tools/iris_vm_sequence.py."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "esp/common/tools"))
sys.path.insert(0, str(REPO / "common/autonomy/tools"))

import iris_vm_sequence
import noob_vm_asm


class IrisVmSequenceTest(unittest.TestCase):
    def _assemble_led_sequence(self) -> bytes:
        # Minimal valid VM v1 LED pulse: LED_RGB(0, 0, 255), SLEEP 250ms, LED_RGB(0, 0, 0), HALT
        src = "\n".join([
            "MOVI r1, 0",
            "MOVI r2, 0",
            "MOVI r3, 255",
            "SYS r0, 130, r1, r2, r3",
            "WAIT 250",
            "SYS r0, 130, r1, r2, r1",
            "HALT",
        ])
        return noob_vm_asm.assemble(src)

    def test_validate_accepts_safe_led_sequence_and_rejects_unsafe_native(self):
        prog = self._assemble_led_sequence()
        out = iris_vm_sequence.handle({"action": "validate", "hex_program": prog.hex()})
        self.assertTrue(out["ok"])
        self.assertTrue(out["valid"])
        self.assertEqual(out["native_calls"], [{"id": 130, "name": "LED_RGB"}])

        # SD_DELETE (105) must be rejected by the allowlist
        bad_src = "MOVI r1, 0\nSYS r0, 105, r1\nHALT\n"
        bad_prog = noob_vm_asm.assemble(bad_src)
        with self.assertRaisesRegex(iris_vm_sequence.SequenceError, "not in Iris's safe VM sequence allowlist"):
            iris_vm_sequence.handle({"action": "validate", "hex_program": bad_prog.hex()})

    def test_run_backs_up_loads_runs_and_restore_recovers(self):
        prog = self._assemble_led_sequence()
        sent: list[str] = []

        def fake_broker(cmd: str) -> str:
            sent.append(cmd)
            return "OK"

        fake_job = {
            "ok": True,
            "status": "done",
            "code": {"breathing.hex": prog.hex(), "LOAD_PLAN.md": "# draft"},
        }
        with mock.patch("dushich_client.get_job_status", return_value=fake_job):
            res = iris_vm_sequence.handle(
                {"action": "run", "job_id": "abc123def456", "save_as": "breathing"},
                call_fn=fake_broker,
            )
        self.assertTrue(res["ok"])
        self.assertEqual(sent, [
            "CALL_TEXT VM_SAVE pre_seq_backup",
            "STOP",
            f"LOAD {prog.hex()}",
            "CALL_TEXT VM_SAVE breathing",
            "RUN",
            "STATUS",
        ])

        sent.clear()
        stop_res = iris_vm_sequence.handle({"action": "stop"}, call_fn=fake_broker)
        self.assertTrue(stop_res["ok"])
        self.assertEqual(sent, ["STOP", "CALL LED_RGB 0 0 0"])

        sent.clear()
        rest_res = iris_vm_sequence.handle({"action": "restore"}, call_fn=fake_broker)
        self.assertTrue(rest_res["ok"])
        self.assertEqual(sent, ["STOP", "CALL_TEXT VM_LOAD_SAVED pre_seq_backup", "RUN", "STATUS"])

    def test_run_aborts_before_stop_or_load_when_backup_fails(self):
        prog = self._assemble_led_sequence()
        sent: list[str] = []

        def failing_backup_broker(cmd: str) -> str:
            sent.append(cmd)
            if cmd.startswith("CALL_TEXT VM_SAVE "):
                return "ERR SD_FULL"
            return "OK"

        with self.assertRaisesRegex(RuntimeError, "VM backup failed for 'pre_seq_backup': ERR SD_FULL"):
            iris_vm_sequence.handle(
                {"action": "run", "hex_program": prog.hex()},
                call_fn=failing_backup_broker,
            )
        self.assertEqual(sent, ["CALL_TEXT VM_SAVE pre_seq_backup"])


if __name__ == "__main__":
    unittest.main()
