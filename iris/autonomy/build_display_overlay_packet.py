#!/usr/bin/env python3
"""Stage the Neo OLED status correction as a hash-pinned packet."""

import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "common/neo/tools/thread_display"
PACKET = "iris-display-overlay-v1"
DEST = Path("usr/local/bin/thread_display")
STAGING = REPO / "iris/private/display-overlay-staging"


def main():
    data = SOURCE.read_bytes()
    manifest = {
        "packet": PACKET,
        "files": [{"path": DEST.as_posix(), "sha256": hashlib.sha256(data).hexdigest(), "mode": "0755"}],
    }
    raw = (json.dumps(manifest, indent=2) + "\n").encode()
    digest = hashlib.sha256(raw).hexdigest()
    stage = STAGING / f"{PACKET}-{digest[:12]}"
    target = stage / DEST
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    target.chmod(0o755)
    (stage / "MANIFEST.json").write_bytes(raw)
    print(json.dumps({"stage": str(stage), "manifest_sha256": digest,
                      "source_sha256": manifest["files"][0]["sha256"]}))


if __name__ == "__main__":
    main()
