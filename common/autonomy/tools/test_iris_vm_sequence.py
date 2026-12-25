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
    def test_board_detail_prefix_does_not_hide_first_program(self):
        names = iris_vm_sequence.parse_saved_list(
            "OK value=3 detail=programs=prog_light_change_start.nvm,runtime_last.run,prog_demo.nvm")
        self.assertEqual(names, ["prog_demo", "prog_light_change_start"])

    def _assemble_led_sequence(self) -> bytes:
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

    def test_validate_accepts_safe_natives_and_rejects_unsafe_natives(self):
        prog = self._assemble_led_sequence()
        out = iris_vm_sequence.handle({"action": "validate", "hex_program": prog.hex()}, retry_delays=(0.0, 0.0))
        self.assertTrue(out["ok"])
        self.assertEqual(out["native_calls"], [{"id": 130, "name": "LED_RGB"}])

        # Built-in sensor detectors (start/poll), passive scans (230/235), SEQUENCE_STATUS (6), NEO_DISPLAY_START (269)
        det_src = "\n".join([
            "SYS r0, 6", "SYS r0, 202", "SYS r0, 206", "SYS r0, 207",
            "SYS r0, 211", "SYS r0, 212", "SYS r0, 216", "SYS r0, 230", "SYS r0, 235", "HALT",
        ])
        det_out = iris_vm_sequence.handle({"action": "validate", "hex_program": noob_vm_asm.assemble(det_src).hex()})
        self.assertEqual([n["id"] for n in det_out["native_calls"]], [6, 202, 206, 207, 211, 212, 216, 230, 235])
        self.assertIn(269, iris_vm_sequence.SAFE_VM_NATIVE_IDS)

        for bad_id, label in ((105, "SD_DELETE"), (201, "POLICE_SEQUENCE"), (226, "IR_REPLAY")):
            bad_prog = noob_vm_asm.assemble(f"MOVI r1, 0\nSYS r0, {bad_id}, r1\nHALT\n")
            with self.assertRaisesRegex(iris_vm_sequence.SequenceError, label):
                iris_vm_sequence.handle({"action": "validate", "hex_program": bad_prog.hex()})

    def test_list_handles_long_prog_names_and_explains_refused_programs(self):
        safe_prog = self._assemble_led_sequence()
        police_prog = noob_vm_asm.assemble("MOVI r1, 1\nSYS r0, 201, r1\nHALT\n")

        def fake_broker(cmd: str) -> str:
            if cmd == "CALL_TEXT VM_LIST_SAVED":
                return "OK value=2 detail=prog_light_change.nvm,prog_police_on_loudness_rise.nvm"
            if '"/programs/prog_light_change.nvm"' in cmd:
                return self._sd_reply("/programs/prog_light_change.nvm", safe_prog, 0)
            if '"/programs/prog_police_on_loudness_rise.nvm"' in cmd:
                return self._sd_reply("/programs/prog_police_on_loudness_rise.nvm", police_prog, 0)
            return "ERR NOT_FOUND"

        listed = iris_vm_sequence.handle({"action": "list"}, call_fn=fake_broker, retry_delays=(0.0, 0.0))
        self.assertTrue(listed["ok"])
        self.assertEqual(listed["runnable_names"], ["prog_light_change"])
        self.assertEqual(len(listed["refused"]), 1)
        self.assertEqual(listed["refused"][0]["name"], "prog_police_on_loudness_rise")
        self.assertIn("POLICE_SEQUENCE", listed["refused"][0]["reason"])

    def test_firmware_snapshot_is_distinct_from_user_slot(self):
        def read(path, **kwargs):
            return path.encode()
        with mock.patch.object(iris_vm_sequence, '_read_sd_path', read):
            for name in ('runtime_last', 'prog_runtime_last'):
                data, path = iris_vm_sequence.read_saved_program(name)
                self.assertEqual(path, f'/programs/{name}.nvm')
                self.assertEqual(data, path.encode())

    def test_read_saved_program_tries_prog_prefix_before_bare_name(self):
        safe_prog = self._assemble_led_sequence()
        tried: list[str] = []

        def fake_broker(cmd: str) -> str:
            tried.append(cmd)
            if '"/programs/prog_my_light.nvm"' in cmd:
                return self._sd_reply("/programs/prog_my_light.nvm", safe_prog, 0)
            return "ERR NOT_FOUND"

        raw, path = iris_vm_sequence.read_saved_program("my_light", call_fn=fake_broker, retry_delays=(0.0, 0.0))
        self.assertEqual(raw, safe_prog)
        self.assertEqual(path, "/programs/prog_my_light.nvm")
        self.assertEqual(len(tried), 1)

    def test_usb_drop_retries_then_raises_clear_unavailable_error(self):
        calls = {"n": 0}

        def flapping_broker(cmd: str) -> str:
            calls["n"] += 1
            if calls["n"] < 2:
                return "ERR broker_upstream_lost"
            return "OK value=0 detail=none"

        ok = iris_vm_sequence.handle({"action": "list"}, call_fn=flapping_broker, retry_delays=(0.0, 0.0))
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["programs"], [])
        self.assertEqual(calls["n"], 2)

        def dead_broker(cmd: str) -> str:
            return "ERR broker_upstream_lost"

        with self.assertRaisesRegex(iris_vm_sequence.BoardUnavailableError, "USB drop"):
            iris_vm_sequence.handle({"action": "list"}, call_fn=dead_broker, retry_delays=(0.0, 0.0))

    def test_restore_refused_before_stop_and_snapshot_confirmed(self):
        replies = []
        def broker(cmd):
            replies.append(cmd)
            return 'OK state=WAITING pc=1 bytes=1 regs=0' if cmd == 'STATUS' else 'OK'
        with mock.patch.object(iris_vm_sequence, 'read_saved_program', return_value=(bytes.fromhex('2002c90000'), 'backup')):
            with self.assertRaisesRegex(ValueError, 'POLICE_SEQUENCE'):
                iris_vm_sequence.handle({'action':'restore'}, broker)
        self.assertEqual(replies, [])
        with mock.patch.object(iris_vm_sequence, 'read_saved_program', side_effect=[(b'\0','backup'), (b'other','runtime')]):
            with self.assertRaisesRegex(RuntimeError, 'snapshot differs'):
                iris_vm_sequence.handle({'action':'restore'}, broker)
        self.assertEqual(replies, ['STOP','LOAD 00','RUN','STATUS'])

    def test_bounded_led_run_directed_to_borrow_before_writes(self):
        import iris_vm_write
        code = iris_vm_write.assemble([[3,5,8,750]], 1)[0]
        with self.assertRaisesRegex(ValueError, 'automatic return'):
            iris_vm_sequence.handle(dict(action='run', hex_program=code.hex()), self.fail)

    def test_second_run_preserves_original_backup_until_overwrite(self):
        prog = self._assemble_led_sequence()
        saved_slots: set[str] = set()
        sent: list[str] = []

        def fake_broker(cmd: str) -> str:
            sent.append(cmd)
            if cmd == "CALL_TEXT VM_LIST_SAVED":
                return "OK value=%d detail=%s" % (len(saved_slots), ",".join(sorted(saved_slots)) or "none")
            if cmd.startswith("CALL_TEXT VM_SAVE "):
                slot = cmd.split()[-1]
                saved_slots.add(f"prog_{slot}")
                return "OK"
            return "OK"

        # First run creates pre_seq_backup
        r1 = iris_vm_sequence.handle({"action": "run", "hex_program": prog.hex()}, call_fn=fake_broker, retry_delays=(0.0, 0.0))
        self.assertFalse(r1["backup"]["kept_existing"])
        self.assertIn("CALL_TEXT VM_SAVE pre_seq_backup", sent)

        # Second run preserves pre_seq_backup without overwriting it
        sent.clear()
        r2 = iris_vm_sequence.handle({"action": "run", "hex_program": prog.hex()}, call_fn=fake_broker, retry_delays=(0.0, 0.0))
        self.assertTrue(r2["backup"]["kept_existing"])
        self.assertNotIn("CALL_TEXT VM_SAVE pre_seq_backup", sent)

    def test_run_aborts_before_stop_or_load_when_backup_fails(self):
        prog = self._assemble_led_sequence()
        sent: list[str] = []

        def failing_backup_broker(cmd: str) -> str:
            sent.append(cmd)
            if cmd == "CALL_TEXT VM_LIST_SAVED":
                return "OK value=0 detail=none"
            if cmd.startswith("CALL_TEXT VM_SAVE "):
                return "ERR SD_FULL"
            return "OK"

        with self.assertRaisesRegex(RuntimeError, "VM backup failed for 'pre_seq_backup': ERR SD_FULL"):
            iris_vm_sequence.handle(
                {"action": "run", "hex_program": prog.hex()},
                call_fn=failing_backup_broker,
                retry_delays=(0.0, 0.0),
            )
        self.assertEqual(sent, ["CALL_TEXT VM_LIST_SAVED", "CALL_TEXT VM_SAVE pre_seq_backup"])


if __name__ == "__main__":
    unittest.main()
