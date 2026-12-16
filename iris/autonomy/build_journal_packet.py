#!/usr/bin/env python3
"""Stage Iris's journal tool (one file) as a hash-pinned install packet for Neo.

The tool is the shared common/autonomy/tools/journal.py; its library,
journal_db.py, is already installed by iris-harness-v1. The same tool is listed in
build_harness_packet.py, so a later harness build carries it too.
Output is a staging tree, never a live install: see IRIS_JOURNAL_PACKET.md.
"""

import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "common/autonomy/tools/journal.py"
STAGING = REPO / "iris/private/journal-staging"
PACKET = "iris-journal-v1"
DEST = "var/lib/noobia/tools/journal.py"
MODE = "0755"


def build(out: Path | None = None) -> Path:
    data = SOURCE.read_bytes()
    manifest = {"packet": PACKET, "files": [
        {"path": DEST, "sha256": hashlib.sha256(data).hexdigest(), "mode": MODE}]}
    raw = (json.dumps(manifest, indent=2) + "\n").encode()
    stage = (out or STAGING) / f"{PACKET}-{hashlib.sha256(raw).hexdigest()[:12]}"
    target = stage / DEST
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    target.chmod(int(MODE, 8))
    (stage / "MANIFEST.json").write_bytes(raw)
    return stage


if __name__ == "__main__":
    stage = build()
    raw = (stage / "MANIFEST.json").read_bytes()
    print(json.dumps({"stage": str(stage), "manifest_sha256": hashlib.sha256(raw).hexdigest(),
                      "files": json.loads(raw)["files"]}))
