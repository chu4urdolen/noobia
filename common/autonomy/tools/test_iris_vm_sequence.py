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
        # Minimal valid VM v1 LED pulse: LED_RGB(0, 0, 255), WAIT 250ms, LED_RGB(0, 0, 0), HALT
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

    def _sd_reply(self, path: str, payload: bytes, offset: int = 0) -> str:
        chunk = payload[offset:offset + iris_vm_sequence.SD_VM_CHUNK]
        eof = 1 if offset + len(chunk) >= len(payload) else 0
        return f"OK value={len(chunk)} detail=path={path} offset={offset} size={len(payload)} data={chunk.hex()} eof={eof}"

    def test_validate_accepts_safe_led_sequence_and_rejects_unsafe_natives(self):
        prog = self._assemble_led_sequence()
        out = iris_vm_sequence.handle({"action": "validate", "hex_program": prog.hex()})
        self.assertTrue(out["ok"])
        self.assertTrue(out["valid"])
        self.assertEqual(out["native_calls"], [{"id": 130, "name": "LED_RGB"}])

        # Built-in sensor detectors (start/poll), SEQUENCE_STATUS, and NEO_DISPLAY_START are allowed
        det_src = "\n".join([
            "SYS r0, 6",
            "SYS r0, 202",
            "SYS r0, 206",
            "SYS r0, 207",
            "SYS r0, 211",
            "SYS r0, 212",
            "SYS r0, 216",
            "HALT",
        ])
        det_out = iris_vm_sequence.handle({"action": "validate", "hex_program": noob_vm_asm.assemble(det_src).hex()})
        self.assertEqual([n["id"] for n in det_out["native_calls"]], [6, 202, 206, 207, 211, 212, 216])
        self.assertIn(269, iris_vm_sequence.SAFE_VM_NATIVE_IDS)

        # SD_DELETE (105), POLICE_SEQUENCE (201), and IR_REPLAY (226) must all be refused
        for bad_id, label in ((105, "SD_DELETE"), (201, "POLICE_SEQUENCE"), (226, "IR_REPLAY")):
            bad_src = f"MOVI r1, 0\nSYS r0, {bad_id}, r1\nHALT\n"
            bad_prog = noob_vm_asm.assemble(bad_src)
            with self.assertRaisesRegex(iris_vm_sequence.SequenceError, label):
                iris_vm_sequence.handle({"action": "validate", "hex_program": bad_prog.hex()})

    def test_list_and_run_saved_program_by_name_with_backup_and_allowlist(self):
        safe_prog = self._assemble_led_sequence()
        police_prog = noob_vm_asm.assemble("MOVI r1, 1\nSYS r0, 201, r1\nHALT\n")
        sent: list[str] = []

        def fake_broker(cmd: str) -> str:
            sent.append(cmd)
            if cmd == "CALL_TEXT VM_LIST_SAVED":
                return "OK value=2 detail=light_change.nvm,police.nvm"
            if '"/programs/light_change.nvm"' in cmd:
                return self._sd_reply("/programs/light_change.nvm", safe_prog, 0)
            if '"/programs/police.nvm"' in cmd:
                return self._sd_reply("/programs/police.nvm", police_prog, 0)
            return "OK"

        listed = iris_vm_sequence.handle({"action": "list"}, call_fn=fake_broker)
        self.assertTrue(listed["ok"])
        self.assertEqual(listed["programs"], ["light_change", "police"])

        # Unsafe saved program (police) is refused BEFORE VM_SAVE or STOP
        sent.clear()
        with self.assertRaisesRegex(iris_vm_sequence.SequenceError, "POLICE_SEQUENCE"):
            iris_vm_sequence.handle({"action": "run", "saved_name": "police"}, call_fn=fake_broker)
        self.assertEqual(len(sent), 1)
        self.assertIn("SD_READ", sent[0])

        # Safe saved program is read, validated, backed up, loaded with validated bytes, and run
        sent.clear()
        res = iris_vm_sequence.handle({"action": "run", "saved_name": "light_change"}, call_fn=fake_broker)
        self.assertTrue(res["ok"])
        self.assertEqual(res["source"], "saved:light_change")
        self.assertEqual(sent, [
            'CALL_MIXED SD_READ 0 256 "/programs/light_change.nvm"',
            "CALL_TEXT VM_SAVE pre_seq_backup",
            "STOP",
            f"LOAD {safe_prog.hex()}",
            "RUN",
            "STATUS",
        ])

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
