#!/usr/bin/env python3
"""Dynamic drop-in ToolRegistry for all Noobs (common/autonomy).

Any Noob can drop a new tool into a drop-in directory (default:
``/var/lib/noobia/tools`` or ``$NOOBIA_TOOLS_DIR``) and it automatically
becomes available on the next turn with zero restarts.

Supported formats in any registered tool directory:
1. Manifest pair (compatible with Lynx's agent-tools):
   - ``<name>.json`` (description, parameters/inputSchema, optional timeout)
   - ``<name>.sh`` or ``<name>.py`` (executable, reads JSON stdin, prints UTF-8 stdout)
2. Single-file self-describing tool (easiest for Noobs to write):
   - ``<name>.py`` or ``<name>.sh`` containing a header comment line:
     ``# NOOBIA_TOOL: {"description": "...", "parameters": {...}, "timeout": 15}``

Safety & contract:
- Tool names must match ``^[a-z][a-z0-9_]{0,63}$``.
- Every tool runs with a bounded timeout (default 15s, max 65s), closed/JSON stdin,
  and returns a structured dict (parsed JSON or ``{"ok": ..., "output": ...}``).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
HEADER_RE = re.compile(r"^#\s*NOOBIA_TOOL:\s*(\{.*\})\s*$")
DEFAULT_DROPIN_DIR = Path(os.environ.get("NOOBIA_TOOLS_DIR", "/var/lib/noobia/tools"))
DEFAULT_TIMEOUT_S = 15
MAX_TIMEOUT_S = 65
MAX_OUTPUT_BYTES = 16384


def _default_parameters() -> dict[str, Any]:
    return {"type": "object", "properties": {}, "required": [], "additionalProperties": False}


def _parse_single_file_header(path: Path) -> dict[str, Any] | None:
    """Inspect the first 25 lines of a script for a `# NOOBIA_TOOL: {...}` metadata header."""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for _ in range(25):
                line = fh.readline()
                if not line:
                    break
                m = HEADER_RE.match(line.strip())
                if m:
                    meta = json.loads(m.group(1))
                    if isinstance(meta, dict) and isinstance(meta.get("description"), str):
                        return meta
    except (OSError, ValueError):
        return None
    return None


def _normalize_schema(meta: dict[str, Any]) -> dict[str, Any]:
    params = meta.get("parameters") or meta.get("inputSchema") or _default_parameters()
    if not isinstance(params, dict):
        params = _default_parameters()
    return params


class ToolRegistry:
    """Scans one or more directories and exposes validated drop-in tools."""

    def __init__(self, dirs: list[str | Path] | None = None):
        if dirs is None:
            dirs = [DEFAULT_DROPIN_DIR]
        self.dirs: list[Path] = [Path(d) for d in dirs]

    def discover(self) -> dict[str, dict[str, Any]]:
        """Discover all valid tools across configured dirs (later dirs override earlier ones)."""
        tools: dict[str, dict[str, Any]] = {}
        for root in self.dirs:
            if not root.is_dir():
                continue
            dir_manifests: set[str] = set()
            # 1. Manifest pairs: <name>.json + (<name>.sh | <name>.py)
            for manifest in sorted(root.glob("*.json")):
                name = manifest.stem
                if not NAME_RE.match(name):
                    continue
                exe = None
                for ext in (".sh", ".py"):
                    cand = root / f"{name}{ext}"
                    if cand.is_file():
                        exe = cand
                        break
                if exe is None:
                    continue
                try:
                    meta = json.loads(manifest.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if not isinstance(meta, dict) or not isinstance(meta.get("description"), str):
                    continue
                timeout = min(MAX_TIMEOUT_S, max(1, int(meta.get("timeout", DEFAULT_TIMEOUT_S))))
                tools[name] = {
                    "name": name,
                    "description": meta["description"],
                    "parameters": _normalize_schema(meta),
                    "timeout": timeout,
                    "executable": exe,
                    "source": "manifest",
                }
                dir_manifests.add(name)
            # 2. Single-file self-describing scripts: <name>.py / <name>.sh with # NOOBIA_TOOL:
            for ext in (".py", ".sh"):
                for script in sorted(root.glob(f"*{ext}")):
                    name = script.stem
                    if not NAME_RE.match(name) or name in dir_manifests:
                        continue
                    meta = _parse_single_file_header(script)
                    if meta is None:
                        continue
                    timeout = min(MAX_TIMEOUT_S, max(1, int(meta.get("timeout", DEFAULT_TIMEOUT_S))))
                    tools[name] = {
                        "name": name,
                        "description": meta["description"],
                        "parameters": _normalize_schema(meta),
                        "timeout": timeout,
                        "executable": script,
                        "source": "single_file",
                    }
        return tools

    def definitions(self, exclude: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
        """Return OpenAI Responses API function-tool definitions."""
        defs = []
        for name, entry in self.discover().items():
            if name in exclude:
                continue
            defs.append({
                "type": "function",
                "name": name,
                "description": entry["description"],
                "parameters": entry["parameters"],
            })
        return defs

    def run(self, name: str, arguments: dict[str, Any] | None = None,
            exclude: frozenset[str] = frozenset()) -> dict[str, Any]:
        """Execute a discovered tool with JSON stdin and bounded timeout."""
        if not isinstance(name, str) or not NAME_RE.match(name) or name in exclude:
            return {"ok": False, "error": f"Unknown or disallowed tool: {name}"}
        entry = self.discover().get(name)
        if entry is None:
            return {"ok": False, "error": f"Tool not found: {name}"}
        exe: Path = entry["executable"]
        cmd = [str(exe)]
        if not os.access(exe, os.X_OK):
            cmd = [sys.executable, str(exe)] if exe.suffix == ".py" else ["/bin/sh", str(exe)]
        payload = json.dumps(arguments or {}).encode("utf-8")
        try:
            proc = subprocess.run(
                cmd,
                input=payload,
                capture_output=True,
                timeout=entry["timeout"],
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": f"Tool {name} timed out after {entry['timeout']}s"}
        except OSError as exc:
            return {"ok": False, "error": f"Tool {name} failed to start: {exc}"}
        out = proc.stdout[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace").strip()
        err = proc.stderr[:2048].decode("utf-8", errors="replace").strip()
        if proc.returncode != 0:
            return {"ok": False, "error": err or out or f"exit {proc.returncode}"}
        if out.startswith("{"):
            try:
                parsed = json.loads(out)
                if isinstance(parsed, dict):
                    parsed.setdefault("ok", True)
                    return parsed
            except ValueError:
                pass
        return {"ok": True, "output": out}


def install_tool(name: str, description: str, code: str, *,
                 parameters: dict[str, Any] | None = None,
                 timeout: int = DEFAULT_TIMEOUT_S,
                 language: str = "python",
                 target_dir: str | Path = DEFAULT_DROPIN_DIR) -> Path:
    """Helper for any Noob to write a validated self-describing tool into the drop-in dir."""
    if not NAME_RE.match(name):
        raise ValueError(f"Invalid tool name: {name!r}")
    if not description or not description.strip():
        raise ValueError("Tool description is required")
    ext = ".py" if language == "python" else ".sh"
    shebang = "#!/usr/bin/env python3" if language == "python" else "#!/bin/sh"
    meta = {
        "description": description.strip(),
        "parameters": parameters or _default_parameters(),
        "timeout": min(MAX_TIMEOUT_S, max(1, int(timeout))),
    }
    header = f"{shebang}\n# NOOBIA_TOOL: {json.dumps(meta, separators=(',', ':'))}\n"
    body = code.lstrip()
    if body.startswith("#!"):
        body = "\n".join(body.splitlines()[1:]) + "\n"
    dest_dir = Path(target_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{name}{ext}"
    tmp = dest.with_suffix(ext + ".tmp")
    tmp.write_text(header + body, encoding="utf-8")
    os.chmod(tmp, 0o755)
    os.replace(tmp, dest)
    return dest
