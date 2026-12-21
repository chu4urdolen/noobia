#!/usr/bin/env python3
"""Install a hash-pinned packet's files with a receipt, and roll it back exactly.  (`packet-apply`)

Runs on the target machine, after `pinned_sync.py` has staged the files.

    packet-apply --state DIR install MANIFEST.json|- --from STAGE_DIR [--root /noobia]
    packet-apply --state DIR rollback PACKET [--root /noobia]
    packet-apply --state DIR list

--state (or $PACKET_APPLY_STATE) is required: receipts and backups live where the
packet says, never in a silent default. MANIFEST may be "-" (stdin), so it can be piped
from the machine that staged it. The stage folder must be pinned_sync's
<packet>-<12 hex> folder, and the manifest's SHA-256 must start with those 12 characters
(--allow-unpinned lifts this, for a local stage made by hand). --protect DIR (repeatable)
refuses the whole packet, before its receipt, if any of its paths lands inside DIR, even
through a symlinked folder. In addition it ALWAYS refuses any path that is inside a
private folder - a `private` part of the path, reached directly or through a link, any
Noob's, wherever it lives: a packet installs reviewed code, never private words. It runs
as the files' owner and needs no root.

The manifest format is the one pinned_sync uses: {"packet": NAME, "files": [{"path", "sha256", "mode"}]}.

Install checks every staged file's hash and mode before it touches anything. It writes
the receipt before the first change and again after every file, so an install cut off
half-way can still be rolled back. It installs each file atomically; a file it replaces
is first copied to the backup folder. Per path, the receipt says "created", "replaced"
(old hash and mode) or "same" (old mode, and the packet that put it there, if any).

Rollback works through the receipt in reverse order:
- it restores what it replaced and removes what it created;
- it leaves alone a file whose content has changed since (a later packet's version);
- it leaves alone a file that another packet still installed also lists (shared files).
Every one of these choices is reported. Nothing outside the manifest's paths is touched.
Output: one JSON object. Exit 0 = done, 1 = refused or failed (nothing half-done on refusal).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+$")
SAFE_PATH = re.compile(r"^[A-Za-z0-9_./-]+$")


def state_dir(value: str | None) -> Path:
    value = value or os.environ.get("PACKET_APPLY_STATE")
    if not value or not Path(value).is_absolute():
        raise ValueError("give --state DIR (absolute) or $PACKET_APPLY_STATE: where receipts and backups live")
    return Path(value)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe_relative(value: str) -> Path:
    path = Path(value)
    if (not SAFE_PATH.fullmatch(value) or path.is_absolute()
            or any(part in ("", ".", "..") for part in path.parts)):
        raise ValueError(f"unsafe path: {value!r}")
    return path


def load_manifest(raw: bytes) -> dict:
    manifest = json.loads(raw.decode("utf-8"))
    if not SAFE_NAME.fullmatch(str(manifest.get("packet", ""))):
        raise ValueError("packet must be a simple name")
    for item in manifest.get("files") or []:
        safe_relative(item["path"])
        if not re.fullmatch(r"[0-9a-f]{64}", item["sha256"]) or not re.fullmatch(r"0[0-7]{3}", item["mode"]):
            raise ValueError(f"bad sha256 or mode for {item['path']}")
    if not manifest.get("files"):
        raise ValueError("manifest has no files")
    return manifest


def receipts(state: Path) -> dict[str, dict]:
    found = {}
    for f in sorted((state / "receipts").glob("*.json")) if (state / "receipts").is_dir() else []:
        found[f.stem] = json.loads(f.read_text())
    return found


def mode_of(path: Path) -> str:
    return f"{path.stat().st_mode & 0o777:04o}"


def write_receipt(state: Path, receipt: dict) -> None:
    (state / "receipts").mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = state / "receipts" / f".{receipt['packet']}.tmp"
    tmp.write_text(json.dumps(receipt, indent=1) + "\n")
    tmp.replace(state / "receipts" / f"{receipt['packet']}.json")


def check_protected(root: Path, rel: str, protect) -> None:
    """Refuse a destination inside a protected folder, also through a symlinked parent."""
    dst = root / rel
    for guard in protect:
        guard = Path(guard)
        for where in (dst, dst.resolve()):
            if where == guard or guard in where.parents or where == guard.resolve() or guard.resolve() in where.parents:
                raise ValueError(f"{rel} is inside protected {guard}: refused")

PRIVATE = "private"


def private_guard(root: Path, rel: str) -> None:
    """Refuse a destination that is inside a private folder, also through a link. (Wish 8,
    Argus 12-12, for the installer: a link into a private folder is refused, so a packet
    cannot reach private words even when the path is a symlink.)"""
    if PRIVATE in Path(rel).parts:
        raise ValueError(f"{rel} is inside a private folder: refused")
    resolved = (root / rel).resolve()
    if PRIVATE in resolved.parts:
        raise ValueError(f"{rel} resolves into a private folder ({resolved}): refused")


def install(raw: bytes, stage: Path, root: Path, state: Path, allow_unpinned: bool = False,
            protect=()) -> dict:
    manifest = load_manifest(raw)
    for item in manifest["files"]:                          # before anything else, even the receipt
        private_guard(root, item["path"])
        check_protected(root, item["path"], protect)
    name = manifest["packet"]
    pinned = re.fullmatch(r"(.+)-([0-9a-f]{12})", stage.name)        # pinned_sync's <packet>-<digest> folder
    if not pinned and not allow_unpinned:
        raise ValueError(f"{stage.name} is not a pinned stage folder (<packet>-<12 hex>); --allow-unpinned to accept")
    if pinned and (pinned.group(1) != name or not hashlib.sha256(raw).hexdigest().startswith(pinned.group(2))):
        raise ValueError(f"manifest {name} does not match the staged packet {stage.name}")
    if name in receipts(state):
        raise ValueError(f"{name} has a receipt already (installed or cut off): roll it back first")
    for item in manifest["files"]:                          # check everything before touching anything
        src = stage / item["path"]
        if src.is_symlink() or not src.is_file() or sha(src) != item["sha256"]:
            raise ValueError(f"staged file missing or hash mismatch: {item['path']}")
        if mode_of(src) != item["mode"]:
            raise ValueError(f"staged file mode {mode_of(src)} is not {item['mode']}: {item['path']}")
    backups = state / "backups" / name
    owners = {f["path"]: n for n, r in receipts(state).items() for f in r["files"]}
    entries, made_dirs = [], []
    receipt = {"packet": name, "status": "installing",
               "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "root": str(root), "files": entries, "dirs": made_dirs}
    write_receipt(state, receipt)                          # before the first change
    made = set(json.loads((state / "dirs.json").read_text())) if (state / "dirs.json").exists() else set()
    for item in manifest["files"]:
        src, dst = stage / item["path"], root / item["path"]
        if dst.is_symlink():
            raise ValueError(f"target is a symlink: {item['path']}")
        if dst.exists() and sha(dst) == item["sha256"]:
            entry = {"path": item["path"], "action": "same", "sha256": item["sha256"], "previous_mode": mode_of(dst)}
            if item["path"] in owners:          # put there by another packet: the last one out removes it
                entry["owner"] = owners[item["path"]]
            entries.append(entry)
            write_receipt(state, receipt)
            if entry["previous_mode"] != item["mode"]:
                os.chmod(dst, int(item["mode"], 8))
            continue
        entry = {"path": item["path"], "sha256": item["sha256"]}
        if dst.exists():
            keep = backups / item["path"]
            keep.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            shutil.copy2(dst, keep)
            entry.update(action="replaced", previous_sha256=sha(dst), previous_mode=mode_of(dst))
        else:
            entry["action"] = "created"
        entries.append(entry)                              # recorded before the file changes
        missing = [d for d in [dst.parent, *dst.parent.parents] if not d.exists() and root in d.parents]
        made_dirs.extend(str(d.relative_to(root)) for d in reversed(missing))
        (state / "dirs.json").write_text(json.dumps(sorted(made | set(made_dirs))) + "\n")
        write_receipt(state, receipt)
        for d in reversed(missing):
            d.mkdir()
        tmp = dst.with_name(f".{dst.name}.packet-new")
        shutil.copyfile(src, tmp)
        os.chmod(tmp, int(item["mode"], 8))
        tmp.replace(dst)
    receipt.update(status="installed", installed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    write_receipt(state, receipt)
    return {"ok": True, "packet": name, "files": {e["path"]: e["action"] for e in entries}}


def rollback(name: str, root: Path, state: Path) -> dict:
    found = receipts(state)
    if name not in found:
        raise ValueError(f"{name} is not installed (no receipt)")
    others = {p["path"] for n, r in found.items() if n != name for p in r["files"]}
    report = {}
    for entry in reversed(found[name]["files"]):
        path, dst = entry["path"], root / entry["path"]
        for leftover in (dst.with_name(f".{dst.name}.packet-new"), dst.with_name(f".{dst.name}.packet-old")):
            leftover.unlink(missing_ok=True)                   # a copy cut off half-way
        if path in others:
            report[path] = "kept: another installed packet lists it"
        elif entry["action"] == "same" and not entry.get("owner"):
            if dst.exists() and entry.get("previous_mode") and mode_of(dst) != entry["previous_mode"]:
                os.chmod(dst, int(entry["previous_mode"], 8))
                report[path] = "kept: was already there; its mode restored"
            else:
                report[path] = "kept: was already there before this packet"
        elif not dst.exists():
            report[path] = "already gone"
        elif sha(dst) != entry["sha256"]:
            if entry["action"] == "replaced" and sha(dst) == entry.get("previous_sha256"):
                report[path] = "kept: still the old file (install was cut off before it)"
            else:
                report[path] = "kept: changed since this packet"
        elif entry["action"] in ("created", "same"):          # "same" here: its owning packet is gone
            dst.unlink()
            for cached in (dst.parent / "__pycache__").glob(f"{dst.stem}.*.pyc") if dst.suffix == ".py" else []:
                cached.unlink()
            report[path] = "removed"
        else:
            keep = state / "backups" / name / path
            tmp = dst.with_name(f".{dst.name}.packet-old")
            shutil.copyfile(keep, tmp)
            os.chmod(tmp, int(entry["previous_mode"], 8))
            tmp.replace(dst)
            report[path] = "restored"
    # Folders any packet created are pruned once empty, whichever packet empties them.
    made = set(json.loads((state / "dirs.json").read_text())) if (state / "dirs.json").exists() else set()
    for rel in sorted(made, key=lambda d: len(Path(d).parts), reverse=True):
        d = root / rel
        cache = d / "__pycache__"
        if cache.is_dir() and not any(cache.iterdir()):
            cache.rmdir()
        try:
            d.rmdir()                                          # only if empty: never removes others' files
            made.discard(rel)
        except FileNotFoundError:
            made.discard(rel)
        except OSError:
            pass
    (state / "dirs.json").write_text(json.dumps(sorted(made)) + "\n")
    (state / "receipts" / f"{name}.json").unlink()
    shutil.rmtree(state / "backups" / name, ignore_errors=True)
    return {"ok": True, "packet": name, "files": report}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    parser.add_argument("--state", help="folder for receipts and backups (required, or $PACKET_APPLY_STATE)")
    p = sub.add_parser("install"); p.add_argument("manifest", help="manifest file, or - for stdin"); p.add_argument("--from", dest="stage", required=True)
    p.add_argument("--root", default=str(NOOBIA))
    p.add_argument("--allow-unpinned", action="store_true", help="accept a stage folder not named <packet>-<digest>")
    p.add_argument("--protect", action="append", default=[], metavar="DIR",
                   help="refuse any manifest path inside DIR (repeatable), e.g. a Noob's private/ and data/")
    p = sub.add_parser("rollback"); p.add_argument("packet"); p.add_argument("--root", default=str(NOOBIA))
    sub.add_parser("list")
    args = parser.parse_args(argv)
    try:
        state = state_dir(args.state)
        if args.cmd == "install":
            raw = sys.stdin.buffer.read(1 << 20) if args.manifest == "-" else Path(args.manifest).read_bytes()
            result = install(raw, Path(args.stage), Path(args.root), state, allow_unpinned=args.allow_unpinned,
                             protect=[Path(d) for d in args.protect])
        elif args.cmd == "rollback":
            result = rollback(args.packet, Path(args.root), state)
        else:
            result = {"ok": True, "packets": {n: r.get("status", "installed") for n, r in receipts(state).items()}}
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
