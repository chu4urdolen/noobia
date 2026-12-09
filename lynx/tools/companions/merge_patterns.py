#!/usr/bin/env python3
"""Add new patterns to Lynx's LIVE pattern store without touching the others.

    merge_patterns.py --store /var/lib/noobia/autonomy/patterns.json --add patterns-companions.json [--dry-run]

Only ids that are not in the store yet are appended (at the end, so the
existing order - which decides matches - is unchanged); existing patterns,
hit counts and the archive stay byte-for-byte the same objects. A copy of the
store is written next to it first (patterns.json.bak-companions-<epoch>).
Run it while noobia-autonomyd is stopped: the daemon keeps the store in memory
and saves it, so an edit under a running daemon would be overwritten.
Prints one JSON line.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time


def merge(store: dict, new: list[dict]) -> tuple[dict, list[str], list[str]]:
    have = {p.get("id") for p in store.get("store", []) + store.get("archive", [])}
    added = [p for p in new if p["id"] not in have]
    skipped = [p["id"] for p in new if p["id"] in have]
    cap = store.get("store_capacity", 200)
    if len(store.get("store", [])) + len(added) > cap:
        raise ValueError(f"store would hold {len(store['store']) + len(added)} patterns, capacity {cap}")
    out = dict(store)
    out["store"] = list(store.get("store", [])) + added
    return out, [p["id"] for p in added], skipped


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", required=True)
    ap.add_argument("--add", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    try:
        store_path = Path(a.store)
        store = json.loads(store_path.read_text(encoding="utf-8"))
        new = json.loads(Path(a.add).read_text(encoding="utf-8"))["store"]
        out, added, skipped = merge(store, new)
        if not a.dry_run and added:
            backup = store_path.with_name(f"{store_path.name}.bak-companions-{int(time.time())}")
            shutil.copy2(store_path, backup)
            with tempfile.NamedTemporaryFile("w", dir=store_path.parent, delete=False, encoding="utf-8") as tf:
                json.dump(out, tf, indent=2, ensure_ascii=False)
            os.chmod(tf.name, store_path.stat().st_mode & 0o777)
            os.replace(tf.name, store_path)
        print(json.dumps({"ok": True, "added": added, "already_there": skipped, "dry_run": a.dry_run,
                          "store_patterns": len(out["store"])}))
        return 0
    except (OSError, ValueError, KeyError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
