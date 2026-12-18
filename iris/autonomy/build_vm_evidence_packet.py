#!/usr/bin/env python3
"""Stage Iris's safe VM-sequence runner and casebook evidence tools for Neo.

Installs:
- common/autonomy/tools/iris_vm_sequence.py -> /var/lib/noobia/tools/iris_vm_sequence.py (0755)
- iris/mcp/iris_tools.py -> /var/lib/noobia/iris/tool-runtime/iris_tools.py (0644)
- iris/mcp/iris_tools.json -> /var/lib/noobia/iris/tool-runtime/iris_tools.json (0644)
- iris_evidence_{add,list,update}.{json,sh} -> /var/lib/noobia/tools/ (0644 / 0755)

No service restart or hardware action; her agent discovers tools on the next turn.
Output is a staging tree, never a live install: see IRIS_VM_EVIDENCE_PACKET.md.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STAGING = REPO / "iris/private/vm-evidence-staging"
PACKET = "iris-vm-evidence-v1"
EVIDENCE_TOOLS = ("iris_evidence_add", "iris_evidence_list", "iris_evidence_update")


def _wrapper_json(tool_def: dict) -> bytes:
    payload = {
        "description": tool_def["description"],
        "inputSchema": tool_def["inputSchema"],
        "timeout": 45,
    }
    return (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _wrapper_sh(name: str) -> bytes:
    return (
        "#!/bin/sh\n"
        f"exec /usr/bin/python3 /var/lib/noobia/iris/tool-runtime/agent_tool.py {name}\n"
    ).encode("utf-8")


def build(out: Path | None = None) -> Path:
    tools_json_raw = (REPO / "iris/mcp/iris_tools.json").read_bytes()
    parsed = json.loads(tools_json_raw)
    tool_list = parsed["tools"] if isinstance(parsed, dict) else parsed
    defs_by_name = {t["name"]: t for t in tool_list}

    payloads: list[tuple[str, bytes, str]] = [
        ("var/lib/noobia/tools/iris_vm_sequence.py",
         (REPO / "common/autonomy/tools/iris_vm_sequence.py").read_bytes(), "0755"),
        ("var/lib/noobia/iris/tool-runtime/iris_tools.py",
         (REPO / "iris/mcp/iris_tools.py").read_bytes(), "0644"),
        ("var/lib/noobia/iris/tool-runtime/iris_tools.json",
         tools_json_raw, "0644"),
    ]
    for name in EVIDENCE_TOOLS:
        if name not in defs_by_name:
            raise ValueError(f"Missing {name} in iris/mcp/iris_tools.json")
        payloads.append((f"var/lib/noobia/tools/{name}.json", _wrapper_json(defs_by_name[name]), "0644"))
        payloads.append((f"var/lib/noobia/tools/{name}.sh", _wrapper_sh(name), "0755"))

    manifest_files = [
        {"path": dest, "sha256": hashlib.sha256(data).hexdigest(), "mode": mode}
        for dest, data, mode in payloads
    ]
    manifest = {"packet": PACKET, "files": manifest_files}
    raw = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    stage = (out or STAGING) / f"{PACKET}-{hashlib.sha256(raw).hexdigest()[:12]}"

    for dest, data, mode in payloads:
        target = stage / dest
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(int(mode, 8))
    (stage / "MANIFEST.json").write_bytes(raw)
    return stage


if __name__ == "__main__":
    stage = build()
    raw = (stage / "MANIFEST.json").read_bytes()
    print(json.dumps({
        "stage": str(stage),
        "manifest_sha256": hashlib.sha256(raw).hexdigest(),
        "files": json.loads(raw)["files"],
    }, indent=2))
