#!/usr/bin/env python3
"""Stage exactly the files in a hash-pinned Noobia packet on another Linux host."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys


NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+$")
SAFE_PATH = re.compile(r"^[A-Za-z0-9_./-]+$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _relative(value: str) -> Path:
    if not isinstance(value, str):
        raise ValueError("file path must be a string")
    path = Path(value)
    if (not value or not SAFE_PATH.fullmatch(value) or path.is_absolute()
            or any(part in ("", ".", "..") for part in path.parts)):
        raise ValueError(f"unsafe relative path: {value!r}")
    if path.parts[0] not in {"common", "argus"}:
        raise ValueError(f"packet may stage only common/ or argus/: {value!r}")
    return path


def read_manifest(path: Path, root: Path = NOOBIA) -> tuple[str, list[dict], str]:
    raw = path.read_bytes()
    manifest = json.loads(raw)
    packet = manifest.get("packet")
    files = manifest.get("files")
    if not isinstance(packet, str) or not SAFE_NAME.fullmatch(packet) or packet in {".", ".."}:
        raise ValueError("packet must be a simple nonempty name")
    if not isinstance(files, list) or not files:
        raise ValueError("files must be a nonempty list")
    seen = set()
    checked = []
    for item in files:
        if not isinstance(item, dict):
            raise ValueError("each file must be an object")
        relative = _relative(item.get("path", ""))
        if str(relative) in seen:
            raise ValueError(f"duplicate path: {relative}")
        seen.add(str(relative))
        expected = item.get("sha256")
        mode = item.get("mode")
        if not isinstance(expected, str) or not SHA256.fullmatch(expected):
            raise ValueError(f"invalid sha256 for {relative}")
        if not isinstance(mode, str) or not re.fullmatch(r"0[0-7]{3}", mode):
            raise ValueError(f"invalid mode for {relative}")
        source = root / relative
        if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"source is not a regular file inside Noobia: {relative}")
        actual = hashlib.sha256(source.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(f"hash mismatch for {relative}: {actual}")
        actual_mode = stat.S_IMODE(source.stat().st_mode)
        if actual_mode != int(mode, 8):
            raise ValueError(f"mode mismatch for {relative}: {actual_mode:04o}")
        checked.append({"path": str(relative), "sha256": expected, "mode": mode})
    return packet, checked, hashlib.sha256(raw).hexdigest()


def stage(host: str, stage_root: str, packet: str, files: list[dict], digest: str,
          manifest_path: Path,
          root: Path = NOOBIA) -> str:
    if not SAFE_NAME.fullmatch(host) or host in {".", ".."}:
        raise ValueError("host must be a simple SSH name")
    base = Path(stage_root)
    if (not base.is_absolute() or not SAFE_PATH.fullmatch(stage_root)
            or not base.is_relative_to(root)
            or any(part in (".", "..") for part in base.parts)):
        raise ValueError(f"stage root must be a safe absolute path under {root}")
    target = str(base / f"{packet}-{digest[:12]}")
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", host]
    subprocess.run(ssh + ["mkdir -p " + shlex.quote(target)], check=True,
                   capture_output=True, timeout=15)
    manifest_remote = str(Path(target) / "manifest.json")
    subprocess.run(ssh + ["cat > " + shlex.quote(manifest_remote)],
                   input=manifest_path.read_bytes(), check=True,
                   capture_output=True, timeout=15)
    file_list = "".join(item["path"] + "\n" for item in files).encode()
    subprocess.run(["rsync", "-a", "--relative", "--no-owner", "--no-group",
                    "--timeout=30", "--files-from=-", "-e",
                    "ssh -o BatchMode=yes -o ConnectTimeout=5",
                    str(root) + "/", f"{host}:{target}/"], input=file_list,
                   check=True, capture_output=True, timeout=120)
    staged = [str(Path(target) / item["path"]) for item in files]
    verify = "sha256sum " + " ".join(shlex.quote(path) for path in [manifest_remote, *staged])
    result = subprocess.run(ssh + [verify], check=True, capture_output=True,
                            text=True, timeout=30)
    found = {}
    for line in result.stdout.splitlines():
        value, _, name = line.partition("  ")
        found[name] = value
    if found.get(manifest_remote) != digest:
        raise RuntimeError("remote manifest hash mismatch")
    for item, name in zip(files, staged):
        if found.get(name) != item["sha256"]:
            raise RuntimeError(f"remote hash mismatch: {item['path']}")
    modes = subprocess.run(ssh + ["stat -c '%a %n' -- " +
                                  " ".join(shlex.quote(path) for path in staged)],
                           check=True, capture_output=True, text=True, timeout=30)
    found_modes = {}
    for line in modes.stdout.splitlines():
        value, _, name = line.partition(" ")
        found_modes[name] = value
    for item, name in zip(files, staged):
        if found_modes.get(name) != format(int(item["mode"], 8), "o"):
            raise RuntimeError(f"remote mode mismatch: {item['path']}")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--host", default="argus")
    parser.add_argument("--stage-root", default=str(NOOBIA / "argus/private/install-staging"))
    parser.add_argument("--apply", action="store_true", help="stage on the host; default is offline verify")
    args = parser.parse_args(argv)
    try:
        packet, files, digest = read_manifest(args.manifest)
        target = stage(args.host, args.stage_root, packet, files, digest, args.manifest) if args.apply else None
        print(json.dumps({"ok": True, "packet": packet, "files": len(files),
                          "manifest_sha256": digest, "staged_at": target}))
        return 0
    except (ValueError, OSError, subprocess.SubprocessError, RuntimeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
