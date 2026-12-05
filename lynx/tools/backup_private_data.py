#!/usr/bin/env python3
"""Private-data backup of Lynx for the V55 Gate 1 freshness check (Gwyn, 2026-12-05).

Reads only four named private folders (never / recursively) and makes consistent SQLite snapshots of
her databases with SQLite's online backup API into a RAM directory on Lynx (/run, tmpfs), then
streams one tar to Nexus. Output goes into a new folder under /noobia/lynx/backups (refuses to
overwrite). Afterwards every snapshot is integrity-checked on Nexus and the receipt is written.
The archive holds private memory and her SIM PIN file (/etc/lynx/cellular.conf): keep it 0600, never
in Git, never quoted in notes.

Usage: backup_private_data.py --out /noobia/lynx/backups/<new-folder>
"""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lynx_wifi_v19_contact import ssh_command  # noqa: E402

PHONE = "192.168.100.107"
BACKUP_ROOT = Path("/noobia/lynx/backups")
ROOTS = ("etc/lynx", "etc/noobia", "var/lib/noobia", "var/lib/lynx-agent")
SNAPSHOTS = (
    "var/lib/noobia/autonomy/events.db",
    "var/lib/noobia/events.retired-h3/events.db",
    "var/lib/noobia/memory/journal.sqlite3",
    "var/lib/noobia/memory/memory.db",
    "var/lib/noobia/memory/notes.db",
    "var/lib/noobia/music/music_box.db",
    "var/lib/noobia/radio/spectrum_history.db",
    "var/lib/noobia/reflex/reflexes.db",
)
SNAP_DIR = "run/lynx-privsnap"

REMOTE_SNAPSHOT = r"""
import os, sqlite3, sys
out = "/" + sys.argv[1]
os.makedirs(out, mode=0o700, exist_ok=False)
for rel in sys.argv[2:]:
    dst = os.path.join(out, rel.replace("/", "__"))
    src = sqlite3.connect("file:/" + rel + "?mode=ro", uri=True, timeout=10)
    dest = sqlite3.connect(dst)
    src.backup(dest)
    dest.close(); src.close()
    os.chmod(dst, 0o600)
print("snapshots", len(sys.argv) - 2)
"""


def remote(command: str, stdin: bytes | None = None, timeout: float = 60) -> bytes:
    argv = ssh_command(PHONE, command)
    argv[-2:-2] = ["-p", "2222"]
    res = subprocess.run(argv, input=stdin, capture_output=True, timeout=timeout)
    if res.returncode:
        raise RuntimeError(f"remote failed ({res.returncode}): {res.stderr[:300]!r}")
    return res.stdout


def save(out: Path) -> dict:
    out = out.resolve()
    if not out.is_relative_to(BACKUP_ROOT):
        raise RuntimeError("output must be under /noobia/lynx/backups")
    archive, receipt = out / "private-data.tar.gz", out / "private-data.json"
    if archive.exists() or receipt.exists():
        raise FileExistsError("private-data archive or receipt already exists")
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(out, 0o700)

    boot_id = remote("cat /proc/sys/kernel/random/boot_id").decode().strip()
    remote(f"rm -rf /{SNAP_DIR}")
    try:
        remote(f"python3 - {SNAP_DIR} " + " ".join(SNAPSHOTS), stdin=REMOTE_SNAPSHOT.encode(), timeout=120)
        tar_cmd = f"tar -C / -cf - {' '.join(ROOTS)} {SNAP_DIR}"
        argv = ssh_command(PHONE, tar_cmd)
        argv[-2:-2] = ["-p", "2222", "-T"]
        raw = subprocess.run(argv, capture_output=True, timeout=600)
        if raw.returncode:
            raise RuntimeError(f"remote tar failed: {raw.stderr[:300]!r}")
        data = raw.stdout
    finally:
        remote(f"rm -rf /{SNAP_DIR}")

    members = tarfile.open(fileobj=io.BytesIO(data)).getmembers()
    names = {m.name for m in members}
    checks = {}
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            for rel in SNAPSHOTS:
                name = f"{SNAP_DIR}/{rel.replace('/', '__')}"
                if name not in names:
                    raise RuntimeError(f"snapshot missing in archive: {rel}")
                path = Path(tmp) / Path(name).name
                path.write_bytes(tar.extractfile(name).read())
                conn = sqlite3.connect(path)
                try:
                    ok = conn.execute("PRAGMA quick_check").fetchone()[0]
                    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
                    counts = {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
                finally:
                    conn.close()
                if ok != "ok":
                    raise RuntimeError(f"quick_check failed for {rel}: {ok}")
                checks[rel] = {"quick_check": ok, "row_counts": counts}

    part = out / "private-data.tar.gz.part"
    with part.open("xb") as fh:
        os.chmod(part, 0o600)
        with gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0) as gz:
            gz.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    compressed = part.read_bytes()
    record = {
        "created_utc": datetime.now(timezone.utc).isoformat(), "boot_id": boot_id,
        "raw_tar_bytes": len(data), "raw_tar_sha256": hashlib.sha256(data).hexdigest(),
        "compressed_bytes": len(compressed), "compressed_sha256": hashlib.sha256(compressed).hexdigest(),
        "member_count": len(members),
        "manifest": {"roots": list(ROOTS), "snapshots": list(SNAPSHOTS), "snapshot_dir": SNAP_DIR},
        "snapshot_checks": checks,
    }
    rpart = out / "private-data.json.part"
    rpart.write_text(json.dumps(record, indent=2) + "\n")
    os.chmod(rpart, 0o600)
    part.rename(archive)
    rpart.rename(receipt)
    return record


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    try:
        r = save(a.out)
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        return 1
    print(json.dumps({"ok": True, "members": r["member_count"], "compressed_bytes": r["compressed_bytes"],
                      "compressed_sha256": r["compressed_sha256"][:16],
                      "snapshots_ok": len(r["snapshot_checks"]), "boot_id": r["boot_id"][:8]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
