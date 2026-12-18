#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Iris safe VM sequence runner: validate a Dushich-written VM LED/sensor sequence (job_id or hex), back up the current VM on SD, load and run it on the ESP32, or stop/restore the previous VM.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["validate","status","run","stop","restore"]},"job_id":{"type":"string","description":"Finished Dushich kind=vm job_id containing a .hex program (for validate/run)."},"hex_program":{"type":"string","description":"Optional raw VM v1 hex bytecode instead of job_id (for validate/run)."},"save_as":{"type":"string","description":"Optional name (a-zA-Z0-9_-, max 24 chars) to save this sequence on SD after loading."},"backup_name":{"type":"string","description":"Backup slot name for backup/restore (default: pre_seq_backup)."}},"required":["action"],"additionalProperties":false},"timeout":30}
"""Drop-in tool for Iris: validate, back up, run, stop, and restore Dushich-built VM sequences."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import socket
import sys
import time
from typing import Any

HERE = Path(__file__).resolve().parent
for cand in (str(HERE.parent), "/home/iris/noobia/autonomy", "/usr/local/lib/noobia/autonomy"):
    if Path(cand).is_dir() and cand not in sys.path:
        sys.path.insert(0, cand)

BROKER_SOCKET = os.environ.get("IRIS_NRP_SOCKET", "/var/lib/noobia/iris/nrp.sock")
NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,24}$")

# Strictly allowlisted safe native function IDs (from iris/COMMANDS.md):
# read-only sensors, timing, LEDs, light patterns, OLED/phrases, agent notify.
# Never includes destructive, credential, Wi-Fi/BLE config, GPIO, or IR-transmit calls.
SAFE_VM_NATIVE_IDS: dict[int, str] = {
    1: "TIME_NOW",
    120: "MIC_LEVEL",
    121: "MIC_ABOVE",
    130: "LED_RGB",
    131: "LED_SIGNAL",
    132: "LED_EXTERNAL",
    190: "TEMP_HUMIDITY_READ",
    191: "ADC_READ",
    192: "LIGHT_READ",
    196: "ULTRASONIC_READ",
    197: "LED_BLUE",
    198: "LED_RED",
    199: "DISTANCE_MM",
    200: "BLUE_BLINK_SEQUENCE",
    201: "POLICE_SEQUENCE",
    223: "ENV_SNAPSHOT",
    224: "ENV_TEMPERATURE",
    225: "ENV_HUMIDITY",
    273: "NEO_OLED_DRAW",
    274: "NEO_OLED_TEXT",
    275: "NEO_LED_SET",
    276: "NEO_LED_STATUS",
    280: "AGENT_NOTIFY",
    282: "DUTY_MODE_GET",
    284: "PHRASE_GET",
    285: "PHRASE_SAY",
    286: "OBSERVE_SNAPSHOT",
    287: "LIGHT_PATTERN_SET",
    288: "LIGHT_PATTERN_PLAY",
}


class SequenceError(ValueError):
    """Raised when a VM bytecode program fails safety or format validation."""


def parse_hex_program(text: str) -> bytes:
    """Parse wire-ready hex bytecode (ignoring whitespace and ';'/'#' comments)."""
    cleaned_lines = []
    for line in (text or "").splitlines():
        for sep in (";", "#"):
            if sep in line:
                line = line.split(sep, 1)[0]
        cleaned_lines.append(line)
    compact = "".join("".join(cleaned_lines).split())
    if not compact:
        raise SequenceError("Empty VM hex program")
    if len(compact) % 2 != 0 or not re.fullmatch(r"[0-9a-fA-F]+", compact):
        raise SequenceError("Invalid hex characters or odd byte length")
    return bytes.fromhex(compact)


def validate_vm_bytecode(program: bytes, allowed_ids: dict[int, str] = SAFE_VM_NATIVE_IDS) -> list[int]:
    """Validate VM v1 opcodes, registers, branch targets, ASCII strings, and safe native IDs.

    Returns the sorted list of native function IDs referenced by the program.
    """
    if not 1 <= len(program) <= 1024:
        raise SequenceError("program length must be 1..1024 bytes")
    pc = 0
    starts: set[int] = set()
    targets: list[tuple[int, int]] = []
    used_natives: set[int] = set()
    fixed = {
        0x00: 0, 0x01: 5, 0x02: 2, 0x03: 3, 0x04: 3,
        0x05: 3, 0x06: 3, 0x10: 2, 0x11: 3, 0x12: 3,
        0x13: 2, 0x14: 0, 0x21: 2, 0x30: 2, 0x31: 2,
    }
    while pc < len(program):
        start = pc
        starts.add(start)
        opcode = program[pc]
        pc += 1
        if opcode in fixed:
            n = fixed[opcode]
            if pc + n > len(program):
                raise SequenceError(f"truncated instruction at byte {start}")
            data = program[pc:pc + n]
            if opcode in (0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x11, 0x12, 0x30, 0x31):
                regs = (
                    data[:1] if opcode in (0x01, 0x11, 0x12, 0x30)
                    else data[1:] if opcode == 0x31
                    else data
                )
                if any(r > 7 for r in regs):
                    raise SequenceError(f"invalid register at byte {start}")
            if opcode in (0x10, 0x13):
                targets.append((start, int.from_bytes(data, "little")))
            elif opcode in (0x11, 0x12):
                targets.append((start, int.from_bytes(data[1:], "little")))
            pc += n
        elif opcode in (0x20, 0x22):
            if pc + 4 > len(program):
                raise SequenceError(f"truncated syscall at byte {start}")
            dst = program[pc]
            native_id = int.from_bytes(program[pc + 1:pc + 3], "little")
            count = program[pc + 3]
            pc += 4
            if dst > 7 or count > 8 or pc + count > len(program):
                raise SequenceError(f"invalid syscall operands at byte {start}")
            if any(r > 7 for r in program[pc:pc + count]):
                raise SequenceError(f"invalid syscall register at byte {start}")
            pc += count
            if native_id not in allowed_ids:
                raise SequenceError(
                    f"native ID {native_id} at byte {start} is not in Iris's safe VM sequence allowlist"
                )
            used_natives.add(native_id)
            if opcode == 0x22:
                if pc >= len(program):
                    raise SequenceError(f"truncated ASCII length at byte {start}")
                length = program[pc]
                pc += 1
                if pc + length > len(program):
                    raise SequenceError(f"truncated ASCII at byte {start}")
                if any(c < 32 or c > 126 for c in program[pc:pc + length]):
                    raise SequenceError(f"non-printable ASCII at byte {start}")
                pc += length
        else:
            raise SequenceError(f"unknown opcode 0x{opcode:02x} at byte {start}")
    for source, target in targets:
        if target not in starts:
            raise SequenceError(f"control flow from byte {source} targets non-instruction byte {target}")
    return sorted(used_natives)


def broker_call(command: str, sock_path: str = BROKER_SOCKET, timeout: float = 10.0) -> str:
    """Send one NRP/1 command over Neo's local Unix broker socket."""
    req = f"vmseq{os.getpid()}x{int(time.time() * 1000) % 100000}"
    frame = f"NRP/1 {req} {command}"
    if "\n" in frame or len(frame) > 4096:
        raise SequenceError("NRP command exceeds single-frame limit")
    prefix = f"NRP/1 {req} "
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(sock_path)
        s.sendall((frame + "\n").encode("utf-8"))
        with s.makefile("rb") as stream:
            for _ in range(200):
                line = stream.readline(8192)
                if not line:
                    break
                reply = line.decode("utf-8", "replace").rstrip("\r\n")
                if reply.startswith(prefix):
                    return reply[len(prefix):]
    raise RuntimeError("NRP broker closed or did not reply")


def _extract_hex_from_job(job_id: str) -> tuple[str, str]:
    import dushich_client  # type: ignore

    res = dushich_client.get_job_status(job_id, include_code=True)
    if not res.get("ok"):
        raise SequenceError(res.get("error") or f"Could not fetch Dushich job {job_id}")
    if res.get("status") != "done":
        raise SequenceError(f"Dushich job {job_id} is not done (status={res.get('status')})")
    code_map = res.get("code") or {}
    for rel, body in sorted(code_map.items()):
        if rel.lower().endswith(".hex"):
            return rel, body
    raise SequenceError(f"No .hex file found in Dushich job {job_id} (files={list(code_map.keys())})")


def _load_and_validate(req: dict[str, Any]) -> tuple[bytes, list[int], str]:
    if req.get("hex_program"):
        source = "inline"
        raw_hex = str(req["hex_program"])
    elif req.get("job_id"):
        source, raw_hex = _extract_hex_from_job(str(req["job_id"]).strip())
    else:
        raise SequenceError("Provide either 'job_id' (from ask_dushich kind=vm) or 'hex_program'")
    program = parse_hex_program(raw_hex)
    natives = validate_vm_bytecode(program)
    return program, natives, source


def handle(req: dict[str, Any], call_fn=broker_call) -> dict[str, Any]:
    action = str(req.get("action") or "status").strip()
    backup_name = str(req.get("backup_name") or "pre_seq_backup").strip()
    if not NAME_RE.match(backup_name):
        raise SequenceError(f"Invalid backup_name {backup_name!r}")

    if action == "status":
        st = call_fn("STATUS")
        saved = call_fn("CALL_TEXT VM_LIST_SAVED")
        return {"ok": True, "action": "status", "vm_status": st, "saved": saved}

    if action == "validate":
        program, natives, source = _load_and_validate(req)
        return {
            "ok": True,
            "action": "validate",
            "valid": True,
            "source": source,
            "bytes": len(program),
            "hex": program.hex(),
            "native_calls": [{"id": nid, "name": SAFE_VM_NATIVE_IDS[nid]} for nid in natives],
        }

    if action == "run":
        program, natives, source = _load_and_validate(req)
        save_as = req.get("save_as")
        if save_as is not None:
            save_as = str(save_as).strip()
            if not NAME_RE.match(save_as):
                raise SequenceError(f"Invalid save_as {save_as!r}")
        backup_reply = call_fn(f"CALL_TEXT VM_SAVE {backup_name}")
        if not backup_reply.startswith("OK"):
            raise RuntimeError(f"VM backup failed for '{backup_name}': {backup_reply}")
        stop_reply = call_fn("STOP")
        load_reply = call_fn(f"LOAD {program.hex()}")
        if not load_reply.startswith("OK"):
            raise RuntimeError(f"VM LOAD failed: {load_reply}")
        saved_reply = call_fn(f"CALL_TEXT VM_SAVE {save_as}") if save_as else None
        run_reply = call_fn("RUN")
        if not run_reply.startswith("OK"):
            raise RuntimeError(f"VM RUN failed: {run_reply}")
        status_reply = call_fn("STATUS")
        return {
            "ok": True,
            "action": "run",
            "source": source,
            "bytes": len(program),
            "native_calls": [{"id": nid, "name": SAFE_VM_NATIVE_IDS[nid]} for nid in natives],
            "backup": {"name": backup_name, "reply": backup_reply},
            "stop": stop_reply,
            "load": load_reply,
            "saved_as": {"name": save_as, "reply": saved_reply} if save_as else None,
            "run": run_reply,
            "vm_status": status_reply,
            "restore_hint": f"Use action='restore' (backup_name='{backup_name}') or action='stop' anytime.",
        }

    if action == "stop":
        stop_reply = call_fn("STOP")
        led_reply = call_fn("CALL LED_RGB 0 0 0")
        return {"ok": True, "action": "stop", "stop": stop_reply, "led_off": led_reply}

    if action == "restore":
        stop_reply = call_fn("STOP")
        load_reply = call_fn(f"CALL_TEXT VM_LOAD_SAVED {backup_name}")
        if not load_reply.startswith("OK"):
            raise RuntimeError(f"VM restore failed for '{backup_name}': {load_reply}")
        run_reply = call_fn("RUN")
        status_reply = call_fn("STATUS")
        return {
            "ok": True,
            "action": "restore",
            "backup_name": backup_name,
            "stop": stop_reply,
            "load": load_reply,
            "run": run_reply,
            "vm_status": status_reply,
        }

    raise SequenceError(f"Unknown action {action!r}")


def main() -> int:
    try:
        raw = sys.stdin.read(32768) if not sys.stdin.isatty() else ""
        req = json.loads(raw) if raw.strip() else {}
        if not isinstance(req, dict):
            raise SequenceError("JSON object expected on stdin")
        out = handle(req)
        print(json.dumps(out, ensure_ascii=False))
        return 0
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
