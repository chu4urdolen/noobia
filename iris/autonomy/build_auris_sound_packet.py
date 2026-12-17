#!/usr/bin/env python3
"""Stage Iris's Auris general sound analysis drop-in tool (one file) for Neo.

Installs common/autonomy/tools/auris_sound.py -> /var/lib/noobia/tools/auris_sound.py (0755).
No service restart or hardware action; her agent discovers drop-in tools on the next turn.
Output is a staging tree, never a live install: see IRIS_AURIS_SOUND_PACKET.md.
"""

import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "common/autonomy/tools/auris_sound.py"
STAGING = REPO / "iris/private/auris-sound-staging"
PACKET = "iris-auris-sound-v1"
DEST = "var/lib/noobia/tools/auris_sound.py"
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
    print(json.dumps({
        "stage": str(stage),
        "manifest_sha256": hashlib.sha256(raw).hexdigest(),
        "files": json.loads(raw)["files"],
    }, indent=2))
