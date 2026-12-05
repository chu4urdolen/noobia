#!/usr/bin/env python3
"""Root extras backup of Lynx (Gwyn, 2026-12-05): the persistent root entries outside
backup_alpine_files.py's ROOTS (data system vendor media srv lost+found fstab.mt6983 mnt/md_ota tmp).

Read-only on Lynx: one `tar -cf -` of named entries over pinned SSH (never / recursively).
Writes root-extras.tar.gz + root-extras.json (0600) into an existing private backup folder,
refusing to overwrite, then re-reads the archive on Nexus to check gzip, sha256 and members.

Usage: backup_root_extras.py --out /noobia/lynx/backups/<folder made by backup_alpine_files.py>
"""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lynx_wifi_v19_contact import ssh_command  # noqa: E402

PHONE = "192.168.100.107"
ROOTS = ("data", "system", "vendor", "media", "srv", "lost+found", "fstab.mt6983", "mnt/md_ota", "tmp")


def ssh(command: str) -> list[str]:
    argv = ssh_command(PHONE, command)
    argv[1:1] = ["-p", "2222"]
    return argv


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, required=True)
    out = ap.parse_args().out
    archive, receipt = out / "root-extras.tar.gz", out / "root-extras.json"
    if not out.is_dir() or archive.exists() or receipt.exists():
        sys.exit(f"refusing: {out} must exist and hold no root-extras yet")
    boot_id = subprocess.run(ssh("cat /proc/sys/kernel/random/boot_id"), capture_output=True,
                             text=True, timeout=20, check=True).stdout.strip()
    present = subprocess.run(ssh("cd / && for r in " + " ".join(ROOTS) + "; do [ -e \"$r\" ] && echo \"$r\"; done"),
                             capture_output=True, text=True, timeout=20, check=True).stdout.split()
    raw = hashlib.sha256()
    raw_bytes = 0
    part = out / "root-extras.tar.gz.part"
    proc = subprocess.Popen(ssh("cd / && nice -n 19 tar -cf - " + " ".join(present)), stdout=subprocess.PIPE)
    with part.open("xb") as fh:
        os.chmod(part, 0o600)
        with gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0) as gz:
            while chunk := proc.stdout.read(1 << 20):
                raw.update(chunk)
                raw_bytes += len(chunk)
                gz.write(chunk)
        fh.flush()
        os.fsync(fh.fileno())
    if proc.wait() not in (0, 1):   # GNU/BusyBox tar: 1 = a live file changed while read
        part.unlink()
        sys.exit(f"tar on Lynx failed: exit {proc.returncode}")
    # Independent re-read: gzip integrity, raw hash and member count from the stored file.
    check = hashlib.sha256()
    with gzip.open(part, "rb") as gz:
        while chunk := gz.read(1 << 20):
            check.update(chunk)
    with tarfile.open(part, "r:gz") as tar:
        members = sum(1 for _ in tar)
    if check.hexdigest() != raw.hexdigest():
        part.unlink()
        sys.exit("re-read hash differs from the streamed hash")
    data = part.read_bytes()
    record = {"roots": present, "raw_tar_bytes": raw_bytes, "raw_tar_sha256": raw.hexdigest(),
              "compressed_bytes": len(data), "compressed_sha256": hashlib.sha256(data).hexdigest(),
              "member_count": members, "live_filesystem": True, "boot_id": boot_id,
              "created_utc": datetime.now(timezone.utc).isoformat()}
    rpart = out / "root-extras.json.part"
    rpart.write_text(json.dumps(record, indent=2) + "\n")
    os.chmod(rpart, 0o600)
    part.rename(archive)
    rpart.rename(receipt)
    print(json.dumps({"state": "verified", "receipt": str(receipt), "members": members}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
