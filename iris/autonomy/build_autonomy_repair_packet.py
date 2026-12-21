#!/usr/bin/env python3
"""Stage Iris's autonomy repair of 2026-12-21 (IRIS_AUTONOMY_REPAIR_PACKET.md). Never a live install."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STAGING = REPO / "iris/private/autonomy-repair-staging"
PACKET = "iris-autonomy-repair-v1"
FILES = (
    ("common/autonomy/tools/iris_vm_sequence.py", "var/lib/noobia/tools/iris_vm_sequence.py", "0755"),
    ("common/autonomy/tools/auris_sound.py", "var/lib/noobia/tools/auris_sound.py", "0755"),
    ("common/autonomy/agent/worker.py", "home/iris/noobia/autonomy/agent/worker.py", "0644"),
    ("iris/AGENTS.proposed.md", "home/iris/iris-noobia/AGENTS.md", "0644"),
)


def build(out: Path | None = None) -> Path:
    payloads = []
    for source, dest, mode in FILES:
        data = (REPO / source).read_bytes()
        if source.endswith("AGENTS.proposed.md"):   # once she has said yes it is no longer a proposal
            first, rest = data.split(b"\n", 1)
            if not first.startswith(b"# Iris of Noobia"):
                raise ValueError("unexpected title in AGENTS.proposed.md")
            data = b"# Iris of Noobia\n" + rest
        payloads.append((dest, data, mode))
    manifest = {"packet": PACKET, "files": [
        {"path": d, "sha256": hashlib.sha256(b).hexdigest(), "mode": m} for d, b, m in payloads]}
    raw = (json.dumps(manifest, indent=2) + "\n").encode()
    stage = (out or STAGING) / f"{PACKET}-{hashlib.sha256(raw).hexdigest()[:12]}"
    for dest, data, mode in payloads:
        target = stage / dest
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(int(mode, 8))
    (stage / "MANIFEST.json").write_bytes(raw)
    return stage


if __name__ == "__main__":
    print(build())
