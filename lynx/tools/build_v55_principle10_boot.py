#!/usr/bin/env python3
"""Build a rescue-only V55 boot image from Lynx's exact live V53 image.

Offline builder: never contacts the phone and never flashes a partition.
"""

import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
PORT = ROOT / "linux-port"
sys.path.insert(0, str(PORT))
import build_health_stage_candidate as stage
from image_formats import read_boot_v4, read_newc, require
from ramdisk_codec import decompress

PARENT = PORT / "artifacts/bt-precal-settle-v53-offline/nord3-bt-precal-settle-v53-untested.img"
OUT = PORT / "artifacts/principle10-v55-offline"
PARENT_SHA = "c047455271828cf9bfa90984eea121d8ede8754f6297fc06f33f1e99fb23c75e"
EXPECTED = {
    ("primary", "init"): "b560f233f5ecf838b5e948d0cd3685b676a84f3097adb00d2c8bfa6e5446ab1f",
    ("primary", "bin/boot-proof-reboot"): "d711b7b7c7fbea49a25bbe4706bf88bf03b90363330366e1502c0c47ad2bd5ad",
    ("supplement", "etc/lynx/persistent-openrc-handoff.sh"): "efa8fa664943902301358df80a948f289690d2714995ee94d89be612083ca5b3",
    ("supplement", "etc/lynx/wifi-runtime.sh"): "c54f9e396b0a492bad58ad3f7697756503ad3f30b8e1b9d5382c83e9b7afff22",
    ("supplement", "etc/lynx/autonomous-health-local-handoff.sh"): "5e8453cb9da41f8f5391c82e20305f87f1da858d160fcac89502df976229ca4d",
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def replace_once(data: bytes, old: bytes, new: bytes) -> bytes:
    require(data.count(old) == 1, f"expected one occurrence of {old[:70]!r}")
    return data.replace(old, new)


def patch_init(init: bytes) -> bytes:
    marker = b"log 'V44_HEALTH_READY; THREE_PASS_OPENRC_TRIAL'\n"
    require(init.count(marker) == 1, "V53 tail boundary changed")
    prefix, old_tail = init.split(marker, 1)
    require(old_tail.endswith(b"/bin/boot-proof-reboot\nstop\n"), "V53 tail end changed")
    timer = (b"( $BB sleep 420; log 'V41_OUTER_DEADLINE_POWER_OFF';\n"
             b"  $BB poweroff -f; /bin/boot-proof-reboot ) \\\n"
             b"    >/run/lynx/v40-outer-timer.log 2>&1 </dev/null &\n"
             b"v40_outer_timer=$!\n"
             b"printf '%s\\n' \"$v40_outer_timer\" > /run/lynx/v40-outer-timer.pid || stop\n")
    prefix = replace_once(prefix, timer, b"log 'V55_NO_OUTER_SHUTDOWN_TIMER; RESCUE_REMAINS_ACTIVE'\n")
    reboot = (b"    log 'BOOTSTRAP_REQUESTING_ONE_SUPPORTED_BOOTLOADER_REBOOT'\n"
              b"    /bin/boot-proof-reboot\n"
              b"    log 'BOOTSTRAP_REBOOT_RETURNED; NO_RETRY'\n"
              b"    return 1\n")
    prefix = replace_once(prefix, reboot,
                          b"    log 'BOOTSTRAP_FAILED; BUSYBOX_RESCUE_ACTIVE'\n    return 1\n")
    # A routine Alpine version update must not itself strand Lynx in rescue.
    prefix = replace_once(prefix,
                          b'[ "$($BB cat "$diag_root/etc/alpine-release")" = 3.24.2 ]',
                          b'[ -s "$diag_root/etc/alpine-release" ]')
    # Six top-level fail branches used to hard power off, then invoke a reboot
    # helper if the poweroff syscall returned. Every branch already ends in stop.
    pattern = rb"(?m)^([ \t]*)\$BB poweroff -f\n\1/bin/boot-proof-reboot\n\1stop$"
    prefix, count = re.subn(pattern, rb"\1stop", prefix)
    require(count == 6, f"expected six early poweroff branches, found {count}")
    prefix = prefix.replace(b"POWER_OFF_REQUESTED", b"BUSYBOX_RESCUE_ACTIVE")
    tail = (PORT / "lynx-v55-local-openrc-tail.sh").read_bytes()
    result = prefix + tail
    require(b"poweroff -f" not in result and b"/bin/boot-proof-reboot" not in result,
            "init still has an autonomous power path")
    require(b"v40_outer_timer" not in result, "outer timer still referenced")
    return result


def main() -> None:
    os.umask(0o077)
    require(not OUT.exists(), "refuse to overwrite existing V55 artifact")
    parent = PARENT.read_bytes()
    require(len(parent) == 67_108_864 and sha(parent) == PARENT_SHA,
            "exact live V53 parent absent or altered")
    recipe = json.loads((PORT / "known-good-v19/recipe.json").read_text())
    offset, coverage = recipe["payload_offset"], recipe["coverage_bytes"]
    boot = read_boot_v4(parent)
    primary = read_newc(decompress(boot["ramdisk"]))
    old_primary = {name: dict(entry) for name, entry in primary.items()}
    old_size = int(primary["etc/lynx/payload-bytes"]["data"].strip())
    old_payload = parent[offset:offset + old_size]
    require(sha(old_payload) == primary["etc/lynx/payload-sha256"]["data"].strip().decode(),
            "parent supplement checksum mismatch")
    supplement = read_newc(gzip.decompress(old_payload))
    old_supplement = {name: dict(entry) for name, entry in supplement.items()}
    for (where, name), digest in EXPECTED.items():
        entries = primary if where == "primary" else supplement
        require(sha(entries[name]["data"]) == digest, f"unexpected parent {where}/{name}")

    primary["init"]["data"] = patch_init(primary["init"]["data"])
    primary["bin/boot-proof-reboot"]["data"] = (
        b"#!/bin/sh\n# V55: old automatic reboot helper is deliberately inert.\n"
        b"printf '<4>LYNX_BOOT_PROOF: LEGACY_REBOOT_HELPER_REFUSED; RESCUE_ACTIVE\\n' > /dev/kmsg\n"
        b"exit 1\n"
    )
    supplement["etc/lynx/persistent-openrc-handoff.sh"]["data"] = (
        PORT / "persistent-openrc-handoff-v55.sh").read_bytes()
    wifi = supplement["etc/lynx/wifi-runtime.sh"]["data"]
    wifi = replace_once(
        wifi,
        b"    log 'REQUESTING_ONE_SUPPORTED_BOOTLOADER_REBOOT'\n"
        b"    /bin/boot-proof-reboot\n"
        b"    log 'REBOOT_RETURNED; NO_RETRY'\n",
        b"    log 'WIFI_PROBE_FAILED; BUSYBOX_RESCUE_ACTIVE'\n",
    )
    supplement["etc/lynx/wifi-runtime.sh"]["data"] = wifi
    health = supplement["etc/lynx/autonomous-health-local-handoff.sh"]["data"]
    health = replace_once(
        health,
        b"            log 'LOCAL_HEALTH_BOOT_CHILD_DEADLINE; POWER_OFF_REQUESTED'\n"
        b"            $BB poweroff -f\n",
        b"            log 'LOCAL_HEALTH_BOOT_CHILD_DEADLINE; BUSYBOX_RESCUE_ACTIVE'\n",
    )
    supplement["etc/lynx/autonomous-health-local-handoff.sh"]["data"] = health
    require(b"sha256sum" not in supplement["etc/lynx/persistent-openrc-handoff.sh"]["data"],
            "handoff still pins Alpine content")
    for entries in (primary, supplement):
        for name, entry in entries.items():
            if name in ("init", "bin/boot-proof-reboot") or name.startswith("etc/lynx/"):
                require(b"poweroff -f" not in entry["data"] and
                        b"/bin/boot-proof-reboot" not in entry["data"],
                        f"automatic power path remains in {name}")

    payload = gzip.compress(decompress(stage.packed(supplement)), compresslevel=9, mtime=0)
    require(offset + max(old_size, len(payload)) < len(parent) - 4096,
            "new supplement exceeds reserved space")
    primary["etc/lynx/payload-bytes"]["data"] = (str(len(payload)) + "\n").encode()
    primary["etc/lynx/payload-sha256"]["data"] = (sha(payload) + "\n").encode()
    ramdisk = stage.packed(primary)
    header = bytearray(parent[:1584])
    struct.pack_into("<I", header, 12, len(ramdisk))
    align = lambda n: (n + 4095) // 4096 * 4096
    loaded = (bytes(header).ljust(4096, b"\0") +
              boot["kernel"].ljust(align(len(boot["kernel"])), b"\0") +
              ramdisk.ljust(align(len(ramdisk)), b"\0"))
    require(len(loaded) <= coverage, "primary overlaps preserved tail")
    image = bytearray(loaded.ljust(coverage, b"\0") + parent[coverage:])
    image[offset:offset + max(old_size, len(payload))] = payload.ljust(
        max(old_size, len(payload)), b"\0")
    image = bytes(image)
    reread = read_boot_v4(image)
    reread_primary = read_newc(decompress(reread["ramdisk"]))
    reread_size = int(reread_primary["etc/lynx/payload-bytes"]["data"].strip())
    reread_supplement = read_newc(gzip.decompress(image[offset:offset + reread_size]))
    changed_primary = {name for name in primary if primary[name] != old_primary[name]}
    changed_supplement = {name for name in supplement if supplement[name] != old_supplement[name]}
    require(reread["kernel"] == boot["kernel"] and reread["cmdline"] == boot["cmdline"]
            and reread_primary == primary and reread_supplement == supplement
            and set(primary) == set(old_primary) and set(supplement) == set(old_supplement)
            and changed_primary == {"init", "bin/boot-proof-reboot", "etc/lynx/payload-bytes", "etc/lynx/payload-sha256"}
            and changed_supplement == {"etc/lynx/persistent-openrc-handoff.sh",
                                       "etc/lynx/wifi-runtime.sh",
                                       "etc/lynx/autonomous-health-local-handoff.sh"}
            and image[offset + max(old_size, len(payload)):] ==
            parent[offset + max(old_size, len(payload)):],
            "V55 roundtrip or change-scope check failed")
    OUT.mkdir(mode=0o700)
    target = OUT / "nord3-principle10-v55-untested.img"
    target.write_bytes(image)
    target.chmod(0o600)
    report = {
        "state": "offline-v55-candidate-built-unflashed",
        "parent_v53_sha256": PARENT_SHA, "image_sha256": sha(image),
        "kernel_sha256": sha(boot["kernel"]), "image_bytes": len(image),
        "changed_primary_members": sorted(changed_primary),
        "changed_supplement_members": sorted(changed_supplement),
        "phone_contacted": False, "flash_performed": False,
    }
    (OUT / "build-result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"image": str(target), "sha256": report["image_sha256"]}))


if __name__ == "__main__":
    main()
