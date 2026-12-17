#!/usr/bin/env python3
"""Stage Iris's Dushich job-done notification fix as a hash-pinned install packet for Neo.

Installs two updated files on Neo (under /home/iris):
- home/iris/noobia/autonomy/dushich_client.py (watcher timeout 4000 s + writes to file-backed senses view)
- home/iris/iris-noobia/autonomy/patterns.json (adds iris-dushich-coding-done pattern)

Both files are already carried by build_harness_packet.py on any future harness rebuild.
Output is a staging tree, never a live install: see IRIS_CODING_NOTICE_PACKET.md.
"""

import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STAGING = REPO / "iris/private/coding-notice-staging"
PACKET = "iris-coding-notice-v1"
FILES = [
    (REPO / "common/autonomy/dushich_client.py", "home/iris/noobia/autonomy/dushich_client.py", "0644"),
    (REPO / "iris/autonomy/patterns.json", "home/iris/iris-noobia/autonomy/patterns.json", "0644"),
]


def build(out: Path | None = None) -> Path:
    entries = []
    payloads = []
    for src, dest, mode in FILES:
        data = src.read_bytes()
        entries.append({"path": dest, "sha256": hashlib.sha256(data).hexdigest(), "mode": mode})
        payloads.append((dest, data, mode))
    manifest = {"packet": PACKET, "files": entries}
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
    stage = build()
    raw = (stage / "MANIFEST.json").read_bytes()
    print(json.dumps({
        "stage": str(stage),
        "manifest_sha256": hashlib.sha256(raw).hexdigest(),
        "files": json.loads(raw)["files"],
    }, indent=2))
