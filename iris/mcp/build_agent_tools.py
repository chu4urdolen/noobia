#!/usr/bin/env python3
"""Build Neo's local agent manifest pairs from Iris's reviewed MCP catalogue.

Output is a staging tree, never a live install. A separate T4 packet hashes,
reviews, installs and rolls it back after Iris consents to the harness.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
RUNTIME = Path("var/lib/noobia/iris/tool-runtime")
TOOLS = Path("var/lib/noobia/tools")
NAME = re.compile(r"iris_[a-z0-9_]+\Z")
PACKET = "iris-agent-tools-v1"
PACKET_NAME = re.compile(r"[a-z0-9][a-z0-9-]{1,63}\Z")


def build(output: Path, catalogue: Path | None = None, packet: str = PACKET) -> Path:
    if not PACKET_NAME.fullmatch(packet):
        raise ValueError("invalid packet id")
    catalogue = catalogue or HERE / "iris_tools.json"
    data = json.loads(catalogue.read_text(encoding="utf-8"))
    tools = data["tools"]
    names = [tool["name"] for tool in tools]
    if len(names) != len(set(names)) or any(not NAME.fullmatch(name) for name in names):
        raise ValueError("duplicate or invalid Iris tool name")
    files: dict[str, tuple[bytes, str]] = {}
    for source in ("agent_tool.py", "iris_tools.py", "iris_tools.json"):
        files[str(RUNTIME / source)] = ((HERE / source).read_bytes(), "0644")
    for tool in tools:
        name = tool["name"]
        meta = {"description": tool["description"] +
                (" [planned: requires a reviewed firmware flash]" if tool["status"] == "planned" else ""),
                "inputSchema": tool["inputSchema"],
                # ToolRegistry clamps to 65 s; slow tools (iris_look: photo + captioner) say so.
                "timeout": min(int(tool.get("timeout", 45)), 65)}
        files[str(TOOLS / f"{name}.json")] = ((json.dumps(meta, sort_keys=True, indent=2) + "\n").encode(), "0644")
        files[str(TOOLS / f"{name}.sh")] = (
            ("#!/bin/sh\nexec /usr/bin/python3 /var/lib/noobia/iris/tool-runtime/agent_tool.py " + name + "\n").encode(), "0755")
    manifest = {"packet": packet, "files": [
        {"path": path, "sha256": hashlib.sha256(body).hexdigest(), "mode": mode}
        for path, (body, mode) in sorted(files.items())]}
    raw = (json.dumps(manifest, indent=2) + "\n").encode()
    stage = output / f"{packet}-{hashlib.sha256(raw).hexdigest()[:12]}"
    stage.mkdir(parents=True, exist_ok=False)
    for path, (body, mode) in files.items():
        dest = stage / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
        dest.chmod(int(mode, 8))
    (stage / "MANIFEST.json").write_bytes(raw)
    return stage


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--packet", default=PACKET, help=f"packet ID (default: {PACKET})")
    args = p.parse_args()
    print(build(args.output, packet=args.packet))


if __name__ == "__main__":
    main()
