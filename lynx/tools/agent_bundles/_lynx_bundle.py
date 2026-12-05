"""Shared runner for Lynx's bundle tools (Gwyn, 2026-12-05; Tom: aggregate, never hide tools).

A bundle is a drop-in tool that runs a family of Lynx's own tools in parallel and returns one
compact digest. Every part stays callable on its own in conversation. This file starts with an
underscore, so the drop-in registry never offers it as a tool; the bundle scripts beside it
import it.

Parts run exactly as the agent runs them: built-ins as `/bin/sh <dir>/<name>.sh` and drop-ins
as `python3 <dir>/<name>.py`, JSON arguments on stdin, environment without keys. The whole
bundle stays inside the registry's 65 s limit: parts get min(own timeout, time left).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import time

BUILTIN_DIR = Path(os.environ.get("LYNX_AGENT_TOOLS_DIR", "/usr/local/share/lynx/agent-tools"))
DROPIN_DIR = Path(os.environ.get("NOOBIA_TOOLS_DIR", "/var/lib/noobia/tools"))
BUDGET_S = 55.0          # registry hard limit is 65 s
PART_CHARS = 1500        # per part in the digest
TOTAL_CHARS = 14000      # registry keeps 16 KiB of stdout
WORKERS = 6


def _env() -> dict:
    return {k: v for k, v in os.environ.items()
            if "KEY" not in k.upper() and not k.startswith(("OPENAI_", "NOOBIA_INFERENCE_"))}


def _command(tool: str) -> list[str] | None:
    sh = BUILTIN_DIR / f"{tool}.sh"
    if sh.is_file() and not sh.is_symlink():
        return ["/bin/sh", str(sh)]
    py = DROPIN_DIR / f"{tool}.py"
    if py.is_file() and not py.is_symlink():
        return [sys.executable, str(py)]
    return None


def _compact(text: str) -> object:
    text = (text or "").strip()
    if text.startswith(("{", "[")):
        try:
            return json.loads(text)
        except ValueError:
            pass
    return text


def _clip(value: object) -> object:
    raw = value if isinstance(value, str) else json.dumps(value, separators=(",", ":"))
    if len(raw) <= PART_CHARS:
        return value
    return raw[:PART_CHARS] + " ...[cut]"


def run_part(part: str, tool: str, args: dict, timeout: float, deadline: float) -> dict:
    cmd = _command(tool)
    if cmd is None:
        return {"part": part, "tool": tool, "ok": False, "error": "tool not installed"}
    left = deadline - time.monotonic()
    if left < 1:
        return {"part": part, "tool": tool, "ok": False, "error": "no time left in this bundle"}
    started = time.monotonic()
    try:
        proc = subprocess.run(cmd, input=json.dumps(args), capture_output=True, text=True,
                              timeout=min(timeout, left), env=_env(), check=False)
    except subprocess.TimeoutExpired:
        return {"part": part, "tool": tool, "ok": False, "error": f"timed out after {min(timeout, left):.0f}s"}
    except OSError as exc:
        return {"part": part, "tool": tool, "ok": False, "error": f"could not start: {exc}"}
    out = _compact(proc.stdout or proc.stderr)
    ok = proc.returncode == 0 and not (isinstance(out, dict) and out.get("ok") is False)
    return {"part": part, "tool": tool, "ok": ok, "s": round(time.monotonic() - started, 1),
            "result": _clip(out)}


def run_bundle(name: str, parts: dict, default: list[str], argv_json: str) -> dict:
    """parts: {part: (tool, args, timeout)}. Arguments: {"parts": [...] or ["all"]}."""
    try:
        request = json.loads(argv_json or "{}") or {}
    except ValueError:
        return {"ok": False, "error": "arguments must be JSON"}
    wanted = request.get("parts") or default
    if not isinstance(wanted, list) or not all(isinstance(p, str) for p in wanted):
        return {"ok": False, "error": "parts must be a list of part names"}
    if "all" in wanted:
        wanted = list(parts)
    unknown = [p for p in wanted if p not in parts]
    if unknown:
        return {"ok": False, "error": f"unknown parts {unknown}; choose from {sorted(parts)} or 'all'"}
    wanted = list(dict.fromkeys(wanted))
    deadline = time.monotonic() + BUDGET_S
    with ThreadPoolExecutor(max_workers=min(WORKERS, len(wanted))) as pool:
        results = list(pool.map(lambda p: run_part(p, *parts[p], deadline), wanted))
    digest = {"ok": any(r["ok"] for r in results), "bundle": name,
              "parts_ok": [r["part"] for r in results if r["ok"]],
              "parts_failed": [r["part"] for r in results if not r["ok"]],
              "results": results,
              "more": sorted(set(parts) - set(wanted))}
    text = json.dumps(digest, separators=(",", ":"))
    for _ in range(2 * len(results)):
        if len(text) <= TOTAL_CHARS:
            break
        biggest = max(results, key=lambda r: len(json.dumps(r.get("result", ""))))
        biggest["result"] = json.dumps(biggest.get("result", ""))[:300] + " ...[cut]"
        text = json.dumps(digest, separators=(",", ":"))
    return digest


def main(name: str, parts: dict, default: list[str]) -> int:
    digest = run_bundle(name, parts, default, sys.stdin.read())
    print(json.dumps(digest, separators=(",", ":")))
    return 0 if digest.get("ok") else 1
