"""Runs a calculation in the virtual machine of an ESP32 Noob, over NRP/1 text lines.

A calculation may use arithmetic, jumps, waits and the VM's own memory, but no SYS calls: it can never move a servo, switch
a light or read a sensor. A board that already has a program of its own is left alone.

Run as a program (by batch.py), it takes one JSON line with the job on stdin and prints the result. A closed stdin means "stop": the board
is then stopped and emptied, even when the process that asked was killed.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import select
import socket
import subprocess
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(NOOBIA / "esp/common/tools"))
import noob_vm_asm as asm  # noqa: E402

PROGRAM_BYTES = 1024


class BoardError(Exception):
    """The board could not be used; the job can go elsewhere."""


def build(source: str) -> bytes:
    """Assemble a calculation; ValueError when it is wrong or wants hardware."""
    for line, word, _ in asm.lines(source):
        if word in ("SYS", "SYS_MIXED"):
            raise ValueError(f"line {line}: {word} reaches hardware; a batch calculation may not")
    code = asm.assemble(source)
    if not 0 < len(code) <= PROGRAM_BYTES:
        raise ValueError(f"program is {len(code)} bytes; a board takes 1 to {PROGRAM_BYTES}")
    return code


class Line:
    """One NRP connection: tcp:ADDRESS:PORT, or cmd:PROGRAM that speaks NRP on stdin and stdout."""

    def __init__(self, where: str):
        kind, _, rest = where.partition(":")
        self.process = self.socket = None
        self.rest, self.number = b"", 0
        try:
            if kind == "tcp":
                host, _, port = rest.rpartition(":")
                self.socket = socket.create_connection((host, int(port)), timeout=8)
                self.reader = self.socket.fileno()
                self.write = self.socket.sendall
            elif kind == "cmd":
                self.process = subprocess.Popen([rest], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
                self.reader = self.process.stdout.fileno()
                self.write = self.process.stdin.write
            else:
                raise BoardError(f"unknown connection {where!r}")
        except OSError as error:
            raise BoardError(f"not reachable: {error}") from None

    def ask(self, command: str, timeout: float = 8) -> str:
        self.number += 1
        me = f"b{self.number}"
        try:
            self.write(f"NRP/1 {me} {command}\n".encode())
            end = time.monotonic() + timeout
            while True:
                while b"\n" in self.rest:
                    line, _, self.rest = self.rest.partition(b"\n")
                    words = line.decode("utf-8", "replace").strip().split(" ", 3)
                    if words[:2] == ["NRP/1", me] and len(words) > 2:   # other lines are events
                        if words[2] != "OK":
                            raise BoardError(f"{command.split()[0]}: {' '.join(words[3:])}")
                        return words[3] if len(words) > 3 else ""
                left = end - time.monotonic()
                if left <= 0 or not select.select([self.reader], [], [], left)[0]:
                    raise BoardError(f"no answer to {command.split()[0]}")
                piece = os.read(self.reader, 4096)
                if not piece:
                    raise BoardError("connection closed")
                self.rest += piece
        except OSError as error:
            raise BoardError(str(error)) from None

    def close(self):
        if self.socket:
            self.socket.close()
        if self.process:
            self.process.kill()
            self.process.communicate()


def run(where: str, code: bytes, seconds: float, stop=lambda: False) -> dict:
    """{'exit', 'stopped', 'seconds', 'registers'}; BoardError when the board is busy or away."""
    line = Line(where)
    try:
        state = line.ask("STATUS")
        if "state=EMPTY" not in state:
            raise BoardError("busy with a program of its own")
        line.ask("LOAD " + code.hex())
        started = time.monotonic()
        try:
            line.ask("RUN")
            wait, why = 0.01, None
            while True:
                status = line.ask("STATUS")
                found = re.search(r"state=(\w+).* regs=(-?\d+(?:,-?\d+)*)", status)
                if not found:
                    raise BoardError(f"answers STATUS with {status[:80]!r}")
                state = found[1]
                if state not in ("RUNNING", "WAITING"):
                    break
                if stop():
                    why = "cancelled"
                elif time.monotonic() - started > seconds:
                    why = f"over its time limit ({seconds} s)"
                if why:
                    line.ask("STOP")
                    break
                time.sleep(wait)
                wait = min(1.0, wait * 1.5)
        finally:
            line.ask("RESET_VM")   # leave the board as it was: empty
        fault = re.search(r"fault=(.*)", status)
        return {"exit": 0 if state == "HALTED" else 1, "stopped": why or (fault and fault[1]), "seconds": round(time.monotonic() - started, 2),
                "registers": [int(r) for r in found[2].split(",")]}
    finally:
        line.close()


def main() -> None:
    ask = json.loads(sys.stdin.buffer.raw.readline())
    try:
        result = run(ask["where"], bytes.fromhex(ask["code"]), ask["seconds"], lambda: bool(select.select([0], [], [], 0)[0]))
    except BoardError as error:
        result = {"refused": str(error)}
    try:
        print(json.dumps(result), flush=True)
    except BrokenPipeError:
        os._exit(1)     # nobody is waiting for the answer any more


if __name__ == "__main__":
    main()
