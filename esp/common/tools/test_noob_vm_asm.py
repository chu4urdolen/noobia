import json
from pathlib import Path
import unittest

from noob_vm_asm import ProgramError, assemble, validate


ROOT = Path(__file__).resolve().parents[3]


class VmAsmTest(unittest.TestCase):
    def test_iris_catalog_matches_existing_wire_programs(self):
        programs = ROOT / "iris" / "programs"
        catalog = {f["code"] for f in json.loads(
            (ROOT / "iris" / "config" / "functions.json").read_text())["functions"]}
        seen = 0
        for source in programs.glob("*.asm"):
            with self.subTest(source=source.name):
                expected = bytes.fromhex(source.with_suffix(".hex").read_text())
                self.assertEqual(assemble(source.read_text(), catalog), expected)
                seen += 1
        self.assertGreaterEqual(seen, 10)

    def test_invalid_instructions_are_rejected_before_deploy(self):
        bad = (b"\x01\x00",  # truncated immediate
               b"\xff",  # unknown opcode
               b"\x02\x08\x00",  # register outside r0..r7
               b"\x10\x01\x00",  # jump into own operand
               b"\x20\x00\x01\x00\x09")  # too many syscall args
        for program in bad:
            with self.subTest(program=program.hex()), self.assertRaises(ProgramError):
                validate(program)
        with self.assertRaisesRegex(ProgramError, "absent from catalog"):
            assemble("SYS r0, UNKNOWN(500)\nHALT", {1})
        with self.assertRaisesRegex(ProgramError, "invalid register"):
            assemble("MOVI r8, 3\nHALT")

    def test_forward_label_and_ascii(self):
        program = assemble('JMP later\nHALT\nlater:\nSYS_MIXED r2, DISPLAY(269), r0, "hello"\nHALT', {269})
        self.assertEqual(program[:3], b"\x10\x04\x00")
        validate(program, {269})


if __name__ == "__main__":
    unittest.main()
