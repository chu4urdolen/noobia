#!/usr/bin/env python3
"""Noob VM v1 assembler and bytecode validator. Never contacts hardware."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import re
import struct
import sys


class ProgramError(ValueError):
    pass


OP = {"HALT": 0x00, "MOVI": 0x01, "MOV": 0x02, "ADD": 0x03,
      "SUB": 0x04, "MUL": 0x05, "DIV": 0x06, "JMP": 0x10,
      "JZ": 0x11, "JNZ": 0x12, "CALL": 0x13, "RET": 0x14,
      "SYS": 0x20, "WAIT": 0x21, "SYS_MIXED": 0x22,
      "LOAD": 0x30, "STORE": 0x31}


def register(value: str) -> int:
    match = re.fullmatch(r"[rR]([0-7])", value.strip())
    if not match:
        raise ProgramError(f"invalid register {value!r}; expected r0..r7")
    return int(match.group(1))


def number(value: str, bits: int, signed: bool = False) -> int:
    try:
        result = int(value, 16 if value.lower().startswith("0x") else 10)
    except ValueError:
        raise ProgramError(f"invalid integer {value!r}") from None
    low = -(1 << (bits - 1)) if signed else 0
    high = (1 << (bits - 1)) - 1 if signed else (1 << bits) - 1
    if not low <= result <= high:
        raise ProgramError(f"{result} outside {bits}-bit {'signed' if signed else 'unsigned'} range")
    return result


def native(value: str, catalog: set[int] | None) -> int:
    match = re.fullmatch(r"(?:[A-Za-z_][A-Za-z_0-9]*\()?([0-9]+)\)?", value.strip())
    if not match:
        raise ProgramError(f"native must carry numeric ID: {value!r}")
    native_id = number(match.group(1), 16)
    if catalog is not None and native_id not in catalog:
        raise ProgramError(f"native ID {native_id} absent from catalog")
    return native_id


def lines(source: str):
    for lineno, raw in enumerate(source.splitlines(), 1):
        line = raw.split(";", 1)[0].strip()
        if not line:
            continue
        listing = re.fullmatch(r"[0-9a-fA-F]{4}\s+(.+)", line)
        if listing:
            line = listing.group(1)
        if line.endswith(":"):
            yield lineno, "LABEL", [line[:-1].strip()]
            continue
        parts = line.split(None, 1)
        mnemonic = parts[0].upper()
        if mnemonic not in OP:
            raise ProgramError(f"line {lineno}: unknown instruction {mnemonic}")
        args = next(csv.reader([parts[1]], skipinitialspace=True)) if len(parts) > 1 else []
        yield lineno, mnemonic, [a.strip() for a in args]


def encode(mnemonic: str, args: list[str], labels: dict[str, int],
           catalog: set[int] | None) -> bytes:
    opcode = OP[mnemonic]
    expected = {"HALT": 0, "MOVI": 2, "MOV": 2, "ADD": 3, "SUB": 3,
                "MUL": 3, "DIV": 3, "JMP": 1, "JZ": 2, "JNZ": 2,
                "CALL": 1, "RET": 0, "WAIT": 1, "LOAD": 2, "STORE": 2}
    if mnemonic in expected and len(args) != expected[mnemonic]:
        raise ProgramError(f"{mnemonic} expects {expected[mnemonic]} operands")
    out = bytearray([opcode])
    if mnemonic == "MOVI":
        out += bytes([register(args[0])]) + struct.pack("<i", number(args[1], 32, True))
    elif mnemonic in ("MOV", "ADD", "SUB", "MUL", "DIV"):
        out += bytes(register(a) for a in args)
    elif mnemonic in ("JMP", "CALL", "JZ", "JNZ"):
        if mnemonic in ("JZ", "JNZ"):
            out.append(register(args[0]))
        target = args[-1]
        out += struct.pack("<H", labels[target] if target in labels else number(target, 16))
    elif mnemonic == "WAIT":
        out += struct.pack("<H", number(args[0], 16))
    elif mnemonic in ("LOAD", "STORE"):
        if mnemonic == "LOAD":
            out += bytes([register(args[0]), number(args[1], 8)])
        else:
            out += bytes([number(args[0], 8), register(args[1])])
    elif mnemonic in ("SYS", "SYS_MIXED"):
        if len(args) < 2:
            raise ProgramError(f"{mnemonic} needs destination and native")
        text = b""
        registers = args[2:]
        if mnemonic == "SYS_MIXED":
            if len(args) < 3:
                raise ProgramError("SYS_MIXED needs an ASCII operand")
            text = args[-1].encode("ascii")
            if len(text) > 255 or any(c < 32 or c > 126 for c in text):
                raise ProgramError("ASCII operand must be printable, at most 255 bytes")
            registers = args[2:-1]
        if len(registers) > 8:
            raise ProgramError("at most eight syscall arguments")
        out += bytes([register(args[0])])
        out += struct.pack("<H", native(args[1], catalog))
        out += bytes([len(registers), *(register(a) for a in registers)])
        if mnemonic == "SYS_MIXED":
            out += bytes([len(text)]) + text
    return bytes(out)


def assemble(source: str, catalog: set[int] | None = None) -> bytes:
    parsed = list(lines(source))
    labels: dict[str, int] = {}
    offset = 0
    for lineno, mnemonic, args in parsed:
        if mnemonic == "LABEL":
            if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", args[0]) or args[0] in labels:
                raise ProgramError(f"line {lineno}: bad or duplicate label {args[0]!r}")
            labels[args[0]] = offset
        else:
            # Placeholder addresses have the same encoded width as real ones.
            placeholder = ["0" if mnemonic in ("JMP", "CALL", "JZ", "JNZ")
                           and i == len(args) - 1 and
                           re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", a) else a
                           for i, a in enumerate(args)]
            try:
                offset += len(encode(mnemonic, placeholder, {}, catalog))
            except (ProgramError, UnicodeEncodeError) as exc:
                raise ProgramError(f"line {lineno}: {exc}") from None
    output = bytearray()
    for lineno, mnemonic, args in parsed:
        if mnemonic == "LABEL":
            continue
        try:
            output += encode(mnemonic, args, labels, catalog)
        except (ProgramError, UnicodeEncodeError) as exc:
            raise ProgramError(f"line {lineno}: {exc}") from None
    validate(bytes(output), catalog)
    return bytes(output)


def validate(program: bytes, catalog: set[int] | None = None) -> None:
    if not 1 <= len(program) <= 1024:
        raise ProgramError("program length must be 1..1024 bytes")
    pc = 0
    starts = set()
    targets = []
    while pc < len(program):
        start = pc
        starts.add(start)
        opcode = program[pc]
        pc += 1
        fixed = {0x00: 0, 0x01: 5, 0x02: 2, 0x03: 3, 0x04: 3,
                 0x05: 3, 0x06: 3, 0x10: 2, 0x11: 3, 0x12: 3,
                 0x13: 2, 0x14: 0, 0x21: 2, 0x30: 2, 0x31: 2}
        if opcode in fixed:
            n = fixed[opcode]
            if pc + n > len(program):
                raise ProgramError(f"truncated instruction at byte {start}")
            data = program[pc:pc+n]
            if opcode in (0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x11, 0x12, 0x30, 0x31):
                regs = (data[:1] if opcode in (0x01, 0x11, 0x12, 0x30) else
                        data[1:] if opcode == 0x31 else data)
                if opcode == 0x30:
                    regs = data[:1]
                if any(r > 7 for r in regs):
                    raise ProgramError(f"invalid register at byte {start}")
            if opcode in (0x10, 0x13):
                targets.append((start, int.from_bytes(data, "little")))
            elif opcode in (0x11, 0x12):
                targets.append((start, int.from_bytes(data[1:], "little")))
            pc += n
        elif opcode in (0x20, 0x22):
            if pc + 4 > len(program):
                raise ProgramError(f"truncated syscall at byte {start}")
            dst = program[pc]
            native_id = int.from_bytes(program[pc+1:pc+3], "little")
            count = program[pc+3]
            pc += 4
            if dst > 7 or count > 8 or pc + count > len(program):
                raise ProgramError(f"invalid syscall operands at byte {start}")
            if any(r > 7 for r in program[pc:pc+count]):
                raise ProgramError(f"invalid syscall register at byte {start}")
            pc += count
            if catalog is not None and native_id not in catalog:
                raise ProgramError(f"native ID {native_id} absent from catalog at byte {start}")
            if opcode == 0x22:
                if pc >= len(program):
                    raise ProgramError(f"truncated ASCII length at byte {start}")
                length = program[pc]
                pc += 1
                if pc + length > len(program):
                    raise ProgramError(f"truncated ASCII at byte {start}")
                if any(c < 32 or c > 126 for c in program[pc:pc+length]):
                    raise ProgramError(f"non-printable ASCII at byte {start}")
                pc += length
        else:
            raise ProgramError(f"unknown opcode 0x{opcode:02x} at byte {start}")
    for source, target in targets:
        if target not in starts:
            raise ProgramError(f"control flow from byte {source} targets non-instruction byte {target}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        catalog = ({int(f["code"]) for f in json.loads(args.catalog.read_text())["functions"]}
                   if args.catalog else None)
        if args.source.suffix == ".asm":
            data = assemble(args.source.read_text(), catalog)
        else:
            data = bytes.fromhex(args.source.read_text())
            validate(data, catalog)
        if args.output:
            args.output.write_bytes(data)
        else:
            print(data.hex())
        return 0
    except (OSError, ValueError, KeyError) as exc:
        print(f"vm: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
