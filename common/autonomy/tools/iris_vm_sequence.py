#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Inspect SD (list), VM status and validate bytes. Use iris_vm_write ask and preview for Dushich LED drafts, then its play for automatic return. Legacy run replaces the active VM and needs manual restore. Restore checks the backup against the same allowlist first. Status may recover a pending loan. For read-only comparison use iris_vm_write compare.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["list","status","validate","run","stop","restore"]},"saved_name":{"type":"string","description":"Name of one of Iris's saved VM programs on SD (from action='list', with or without 'prog_' prefix; for validate/run)."},"job_id":{"type":"string","description":"Dushich VM job, validate only"},"hex_program":{"type":"string","description":"Optional raw VM v1 hex bytecode instead of saved_name/job_id (for validate/run)."},"save_as":{"type":"string","description":"Optional name (a-zA-Z0-9_-, max 32 chars) to save this sequence on SD after loading."},"backup_name":{"type":"string","description":"Backup slot name for backup/restore (default: pre_seq_backup; existing backup is kept across multiple runs unless overwrite_backup=true)."},"overwrite_backup":{"type":"boolean","description":"Set true to replace an existing backup_name slot (default false: keeps the original backup)."}},"required":["action"],"additionalProperties":false},"timeout":45}
"""Drop-in tool for Iris: list, validate, back up, run, stop, and restore saved or Dushich-built VM sequences."""

from __future__ import annotations

import fcntl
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
# Firmware Esp32VmProgramStore::validName allows up to 32 chars and prefixes saved files with "prog_".
NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,32}$")
SAVED_NAME_RE = re.compile(r"^(?:prog_)?[a-zA-Z0-9_-]{1,32}$")
SD_VM_CHUNK = 256
MAX_VM_BYTES = 1024
TRANSIENT_DELAYS_S = (3.0, 4.0)
TRANSIENT_ERR_MARKERS = ("broker_upstream_lost", "upstream_lost", "timeout", "disconnected", "not connected")

# Strictly allowlisted safe native function IDs (from iris/COMMANDS.md):
# read-only sensors, finite passive scans, timing, gentle LEDs, light patterns, OLED/phrases, agent notify.
# Never includes destructive, credential, Wi-Fi/BLE config, GPIO, police-siren/strobe, or IR-transmit calls.
SAFE_VM_NATIVE_IDS: dict[int, str] = {
    1: "TIME_NOW",
    6: "SEQUENCE_STATUS",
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
    202: "ULTRASONIC_CHANGE_START",
    206: "ULTRASONIC_CHANGE_POLL",
    207: "LIGHT_CHANGE_START",
    211: "LIGHT_CHANGE_POLL",
    212: "MIC_RISE_START",
    216: "MIC_RISE_POLL",
    223: "ENV_SNAPSHOT",
    224: "ENV_TEMPERATURE",
    225: "ENV_HUMIDITY",
    230: "RSSI_THREAD_START",
    235: "IR_THREAD_START",
    269: "NEO_DISPLAY_START",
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

# Known disallowed native names for clearer refusal messages.
DISALLOWED_NATIVE_HINTS: dict[int, str] = {
    105: "SD_DELETE",
    143: "VM_DELETE_SAVED",
    201: "POLICE_SEQUENCE",
    226: "IR_REPLAY",
    252: "IR_REPLAY_LAST",
}


class SequenceError(ValueError):
    """Raised when a VM bytecode program fails safety or format validation."""


class BoardUnavailableError(RuntimeError):
    """Raised when Iris's ESP32 board is unreachable (e.g. brief USB drop)."""


def _is_transient_reply(reply: str) -> bool:
    low = (reply or "").lower()
    return low.startswith("err") and any(tok in low for tok in TRANSIENT_ERR_MARKERS)


def _call_with_retry(command: str, call_fn=None, retry_delays: tuple[float, ...] = TRANSIENT_DELAYS_S) -> str:
    """Call the NRP broker with brief retries across ~3s USB drops; never fake empty OK."""
    fn = call_fn or broker_call
    last_err = ""
    for attempt in range(len(retry_delays) + 1):
        try:
            reply = fn(command)
        except (OSError, RuntimeError, TimeoutError) as exc:
            last_err = str(exc)
            if attempt < len(retry_delays):
                time.sleep(retry_delays[attempt])
                continue
            raise BoardUnavailableError(
                f"your board is not answering just now (USB drop: {last_err}); try again in a few seconds"
            ) from None
        if _is_transient_reply(reply):
            last_err = reply
            if attempt < len(retry_delays):
                time.sleep(retry_delays[attempt])
                continue
            raise BoardUnavailableError(
                f"your board is not answering just now (USB drop: {reply}); try again in a few seconds"
            )
        return reply
    raise BoardUnavailableError(
        f"your board is not answering just now (USB drop: {last_err}); try again in a few seconds"
    )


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
    if not 1 <= len(program) <= MAX_VM_BYTES:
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
                hint = DISALLOWED_NATIVE_HINTS.get(native_id)
                label = f"{native_id} ({hint})" if hint else str(native_id)
                raise SequenceError(
                    f"native ID {label} at byte {start} is not in Iris's safe VM sequence allowlist"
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


def parse_saved_list(reply: str) -> list[str]:
    """Extract sorted saved program names from a VM_LIST_SAVED NRP reply. Raises on non-OK."""
    text = (reply or "").strip()
    if not text.startswith("OK"):
        raise BoardUnavailableError(
            f"your board is not answering just now (VM_LIST_SAVED: {text or 'empty reply'}); try again in a few seconds"
        )
    m = re.search(r"\bdetail=(.+)$", text)
    raw = (m.group(1).strip() if m else text[2:].strip()).removeprefix("programs=")
    if not raw or raw in ("none", "(none)", "empty"):
        return []
    names = []
    for tok in re.split(r"[\s,]+", raw):
        clean = tok.strip().removesuffix(".nvm")
        if clean and SAVED_NAME_RE.match(clean):
            names.append(clean)
    return sorted(dict.fromkeys(names))


def _read_sd_path(sd_path: str, call_fn=broker_call, retry_delays: tuple[float, ...] = TRANSIENT_DELAYS_S) -> bytes | None:
    """Read one /programs/*.nvm file via SD_READ. Returns None if not found on SD; raises on USB drop."""
    data = bytearray()
    total_size: int | None = None
    for _ in range(16):
        reply = _call_with_retry(
            f'CALL_MIXED SD_READ {len(data)} {SD_VM_CHUNK} "{sd_path}"',
            call_fn=call_fn,
            retry_delays=retry_delays,
        )
        if not reply.startswith("OK "):
            if len(data) == 0:
                return None
            raise SequenceError(f"SD_READ failed mid-file for {sd_path}: {reply[:160]}")
        fields = dict(kv.split("=", 1) for kv in reply.split() if "=" in kv)
        size = int(fields.get("size", "-1"))
        offset = int(fields.get("offset", "-1"))
        if total_size is None:
            if not 1 <= size <= MAX_VM_BYTES:
                raise SequenceError(f"Saved program '{sd_path}' size {size} is outside 1..{MAX_VM_BYTES} bytes")
            total_size = size
        if size != total_size or offset != len(data):
            raise SequenceError(f"Saved program '{sd_path}' changed or chunk out of order")
        chunk = bytes.fromhex(fields.get("data", ""))
        if not chunk and fields.get("eof") != "1":
            raise SequenceError(f"Empty SD_READ chunk before EOF for '{sd_path}'")
        data += chunk
        if fields.get("eof") == "1":
            break
    if total_size is None or len(data) != total_size:
        raise SequenceError(f"Short read for saved program '{sd_path}' ({len(data)} of {total_size} bytes)")
    return bytes(data)


def read_saved_program(saved_name: str, call_fn=broker_call,
                       retry_delays: tuple[float, ...] = TRANSIENT_DELAYS_S) -> tuple[bytes, str]:
    """Read a saved program from SD via SD_READ, bare runtime_last is the firmware snapshot, distinct from prog_runtime_last."""
    clean = saved_name.strip().removesuffix(".nvm")
    if not SAVED_NAME_RE.match(clean):
        raise SequenceError(f"Invalid saved_name {saved_name!r} (expected up to 32 chars of a-z, A-Z, 0-9, _, -)")
    candidates = [f"/programs/{clean}.nvm"] if clean.startswith("prog_") or clean == "runtime_last" else [
        f"/programs/prog_{clean}.nvm",
        f"/programs/{clean}.nvm",
    ]
    for sd_path in candidates:
        raw = _read_sd_path(sd_path, call_fn=call_fn, retry_delays=retry_delays)
        if raw is not None:
            return raw, sd_path
    raise SequenceError(f"Saved program '{clean}' not found on SD (tried {', '.join(candidates)})")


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


def _load_and_validate(req: dict[str, Any], call_fn=broker_call,
                       retry_delays: tuple[float, ...] = TRANSIENT_DELAYS_S) -> tuple[bytes, list[int], str]:
    if req.get("saved_name"):
        clean = str(req["saved_name"]).strip().removesuffix(".nvm")
        program, sd_path = read_saved_program(clean, call_fn=call_fn, retry_delays=retry_delays)
        natives = validate_vm_bytecode(program)
        return program, natives, f"saved:{clean} ({sd_path})"
    if req.get("hex_program"):
        source = "inline"
        raw_hex = str(req["hex_program"])
    elif req.get("job_id"):
        source, raw_hex = _extract_hex_from_job(str(req["job_id"]).strip())
    else:
        raise SequenceError("Provide 'saved_name' (from action='list'), 'job_id' (from ask_dushich kind=vm), or 'hex_program'")
    program = parse_hex_program(raw_hex)
    natives = validate_vm_bytecode(program)
    return program, natives, source


def _inspect_saved_programs(names: list[str], call_fn=broker_call,
                            retry_delays: tuple[float, ...] = TRANSIENT_DELAYS_S) -> list[dict[str, Any]]:
    """Inspect each saved program so Iris sees which ones are runnable and why any are refused."""
    items: list[dict[str, Any]] = []
    for name in names:
        detail = {"name": name}
        try:
            program, sd_path = read_saved_program(name, call_fn=call_fn, retry_delays=retry_delays)
            detail.update(path=sd_path, bytes=len(program))
            natives = validate_vm_bytecode(program)
            items.append({
                "name": name,
                "path": sd_path,
                "bytes": len(program),
                "runnable": True,
                "native_calls": [SAFE_VM_NATIVE_IDS[n] for n in natives],
            })
        except SequenceError as exc:
            items.append({**detail, "runnable": False, "reason": str(exc)})
    return items


def handle(req: dict[str, Any], call_fn=broker_call,
           retry_delays: tuple[float, ...] = TRANSIENT_DELAYS_S) -> dict[str, Any]:
    action = str(req.get("action") or "status").strip()
    backup_name = str(req.get("backup_name") or "pre_seq_backup").strip()
    if not NAME_RE.match(backup_name):
        raise SequenceError(f"Invalid backup_name {backup_name!r}")

    if action == "list":
        saved = _call_with_retry("CALL_TEXT VM_LIST_SAVED", call_fn=call_fn, retry_delays=retry_delays)
        names = parse_saved_list(saved)
        inspected = _inspect_saved_programs(names, call_fn=call_fn, retry_delays=retry_delays)
        return {
            "ok": True,
            "action": "list",
            "programs": inspected,
            "runnable_names": [p["name"] for p in inspected if p["runnable"]],
            "refused": [{"name": p["name"], "reason": p["reason"]} for p in inspected if not p["runnable"]],
            "raw": saved,
        }

    if action == "status":
        st = _call_with_retry("STATUS", call_fn=call_fn, retry_delays=retry_delays)
        if not st.startswith("OK"):
            raise BoardUnavailableError(
                f"your board is not answering just now (STATUS: {st}); try again in a few seconds"
            )
        saved = _call_with_retry("CALL_TEXT VM_LIST_SAVED", call_fn=call_fn, retry_delays=retry_delays)
        names = parse_saved_list(saved)
        return {
            "ok": True,
            "action": "status",
            "vm_status": st,
            "programs": names,
            "saved": saved,
        }

    if action == "validate":
        program, natives, source = _load_and_validate(req, call_fn=call_fn, retry_delays=retry_delays)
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
        program, natives, source = _load_and_validate(req, call_fn=call_fn, retry_delays=retry_delays)
        if req.get('job_id'):
            raise SequenceError('Use iris_vm_write preview with job_id and a fresh name first, then choose play separately')
        if natives == [130] and program.endswith(bytes([0x20, 7, 130, 0, 3, 0, 0, 0, 0])):
            import iris_vm_write
            steps = iris_vm_write.decode(program)
            raise SequenceError(f'Use iris_vm_write draft with steps={steps} then play by name for automatic return')
        save_as = req.get("save_as")
        if save_as is not None:
            save_as = str(save_as).strip()
            if not NAME_RE.match(save_as):
                raise SequenceError(f"Invalid save_as {save_as!r}")

        # Keep the first original backup across multiple runs unless caller asks to overwrite it.
        overwrite_backup = bool(req.get("overwrite_backup", False))
        existing_saved = parse_saved_list(
            _call_with_retry("CALL_TEXT VM_LIST_SAVED", call_fn=call_fn, retry_delays=retry_delays)
        )
        has_backup = (backup_name in existing_saved) or (f"prog_{backup_name}" in existing_saved)
        if has_backup and not overwrite_backup:
            backup_info = {"name": backup_name, "kept_existing": True, "reply": "existing original backup preserved"}
        else:
            backup_reply = _call_with_retry(f"CALL_TEXT VM_SAVE {backup_name}", call_fn=call_fn, retry_delays=retry_delays)
            if not backup_reply.startswith("OK"):
                raise RuntimeError(f"VM backup failed for '{backup_name}': {backup_reply}")
            backup_info = {"name": backup_name, "kept_existing": False, "reply": backup_reply}

        stop_reply = _call_with_retry("STOP", call_fn=call_fn, retry_delays=retry_delays)
        load_reply = _call_with_retry(f"LOAD {program.hex()}", call_fn=call_fn, retry_delays=retry_delays)
        if not load_reply.startswith("OK"):
            raise RuntimeError(f"VM LOAD failed: {load_reply}")
        saved_reply = _call_with_retry(f"CALL_TEXT VM_SAVE {save_as}", call_fn=call_fn, retry_delays=retry_delays) if save_as else None
        run_reply = _call_with_retry("RUN", call_fn=call_fn, retry_delays=retry_delays)
        if not run_reply.startswith("OK"):
            raise RuntimeError(f"VM RUN failed: {run_reply}")
        status_reply = _call_with_retry("STATUS", call_fn=call_fn, retry_delays=retry_delays)
        return {
            "ok": True,
            "action": "run",
            "source": source,
            "bytes": len(program),
            "native_calls": [{"id": nid, "name": SAFE_VM_NATIVE_IDS[nid]} for nid in natives],
            "backup": backup_info,
            "stop": stop_reply,
            "load": load_reply,
            "saved_as": {"name": save_as, "reply": saved_reply} if save_as else None,
            "run": run_reply,
            "vm_status": status_reply,
            "restore_hint": f"Use action='restore' (backup_name='{backup_name}') or action='stop' anytime.",
        }

    if action == "stop":
        stop_reply = _call_with_retry("STOP", call_fn=call_fn, retry_delays=retry_delays)
        led_reply = _call_with_retry("CALL LED_RGB 0 0 0", call_fn=call_fn, retry_delays=retry_delays)
        return {"ok": True, "action": "stop", "stop": stop_reply, "led_off": led_reply}

    if action == "restore":
        program, _ = read_saved_program(backup_name, call_fn=call_fn, retry_delays=retry_delays)
        validate_vm_bytecode(program)
        stop_reply = call_fn("STOP")
        if not stop_reply.startswith("OK"):
            raise RuntimeError(f"VM STOP failed: {stop_reply}")
        load_reply = call_fn("LOAD " + program.hex())
        if not load_reply.startswith("OK"):
            raise RuntimeError(f"VM restore failed for '{backup_name}': {load_reply}")
        run_reply = call_fn("RUN")
        if not run_reply.startswith("OK"):
            raise RuntimeError(f"VM RUN failed: {run_reply}")
        status_reply = _call_with_retry("STATUS", call_fn=call_fn, retry_delays=retry_delays)
        if (f"bytes={len(program)} " not in status_reply or
                not any(f"state={state} " in status_reply for state in ("WAITING", "RUNNING", "HALTED"))):
            raise RuntimeError(f"Restore unconfirmed: {status_reply}")
        runtime = read_saved_program("runtime_last", call_fn=call_fn, retry_delays=retry_delays)[0]
        if runtime != program:
            raise RuntimeError("Restore unconfirmed: startup snapshot differs")
        return {
            "ok": True,
            "active": "state=HALTED " not in status_reply,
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
        root = Path.home() / 'iris-noobia' / 'vm-drafts'
        if req.get('action', 'status') == 'status' and (root/'pending').exists():
            import iris_vm_write
            out = iris_vm_write.handle({'action': 'check'})
            out.update(handle(req))
        elif req.get('action') in ('run', 'stop', 'restore'):
            root.mkdir(mode=0o700, exist_ok=True)
            with (root/'lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if (root/'pending').exists():
                    raise SequenceError('Use iris_vm_write check to return your borrowed slot first')
                out = handle(req)
        else:
            out = handle(req)
        print(json.dumps(out, ensure_ascii=False))
        return 0
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
