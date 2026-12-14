#!/usr/bin/env python3
"""Verify Iris NRP packet source hashes and make packet-apply stage folders.

This command only writes inside iris/private/packet-staging on Nexus. Transfer
the resulting folders to Neo after independent review and live preflight.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
MAP = {
    "iris-nrp-user-v1": {
        "home/iris/iris-nrp-broker.py": "common/autonomy/nrp_broker.py",
        "var/lib/noobia/iris/nrp_client.py": "common/autonomy/nrp_client.py",
        "home/iris/iris-senses-relay.py": "iris/senses/relay.py",
        "home/iris/iris-senses-watch.sh": "iris/senses/iris-senses-watch.sh",
        "home/iris/iris-nrp-watch.sh": "iris/senses/iris-nrp-watch.sh",
        "home/iris/irisctl-usb": "common/neo/irisctl-usb",
        "home/iris/iris-photo-gif": "common/neo/tools/iris-photo-gif",
    },
    "iris-nrp-root-v1": {
        "usr/local/bin/noob-files": "common/neo/tools/noob-files",
        "usr/local/bin/irisctl-usb": "common/neo/irisctl-usb",
        "etc/systemd/system/noob-neod.service.d/10-nrp-broker.conf": "iris/senses/10-nrp-broker.conf",
    },
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build(output: Path) -> list[Path]:
    made = []
    for packet, sources in MAP.items():
        manifest_path = HERE / ("BROKER_USER_MANIFEST.json" if "user" in packet
                                else "BROKER_ROOT_MANIFEST.json")
        raw = manifest_path.read_bytes()
        manifest = json.loads(raw)
        if manifest["packet"] != packet or set(sources) != {x["path"] for x in manifest["files"]}:
            raise ValueError(f"manifest paths do not match {packet}")
        folder = output / f"{packet}-{sha(raw)[:12]}"
        if folder.exists():
            raise FileExistsError(folder)
        for item in manifest["files"]:
            source = ROOT / sources[item["path"]]
            data = source.read_bytes()
            if sha(data) != item["sha256"]:
                raise ValueError(f"source hash changed: {source}")
            target = folder / item["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            os.chmod(target, int(item["mode"], 8))
        shutil.copy2(manifest_path, folder / "MANIFEST.json")
        made.append(folder)
    return made


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path,
                        default=ROOT / "iris/private/packet-staging")
    args = parser.parse_args()
    for path in build(args.output):
        print(path)


if __name__ == "__main__":
    main()
