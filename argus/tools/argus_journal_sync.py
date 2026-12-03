#!/usr/bin/env python3
"""Read registered Nexus and Lynx journals; send exact copies to Argus."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys

from argus_journals import MAX_JOURNAL_BYTES, SOURCES


NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
REMOTE = NOOBIA / "argus/tools/argus_journals.py"
sys.path.insert(0, str(NOOBIA / "common/autonomy"))
import journal_db  # type: ignore  # noqa: E402

sys.path.insert(0, str(NOOBIA / "common/tools"))
import contact_book  # type: ignore  # noqa: E402
sys.path.insert(0, str(NOOBIA / "lynx/tools"))
from lynx_wifi_v19_contact import ssh_command  # type: ignore  # noqa: E402


def read_source(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_JOURNAL_BYTES:
            raise ValueError(f"unsafe journal source: {path}")
        with os.fdopen(os.dup(descriptor), "rb") as file:
            data = file.read(MAX_JOURNAL_BYTES + 1)
        after = os.fstat(descriptor)
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError(f"journal changed while reading: {path}")
        if not data or len(data) > MAX_JOURNAL_BYTES:
            raise ValueError(f"journal size outside 1 byte to 2 MiB: {path}")
        return data, after.st_mtime_ns
    finally:
        os.close(descriptor)


def transfer(source, data, mtime_ns):
    if not data or len(data) > MAX_JOURNAL_BYTES:
        raise ValueError(f"journal export too large: {source}")
    command = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                   "-o", "ConnectTimeout=5", "argus", "python3", str(REMOTE),
                   "capture", source, "--mtime-ns", str(mtime_ns)]
    try:
        completed = subprocess.run(command, input=data, capture_output=True,
                                   timeout=30, check=False)
    except subprocess.TimeoutExpired as error:
        raise ValueError(f"Argus journal transfer timed out for {source}") from error
    if completed.returncode:
        detail = completed.stderr.decode(errors="replace").strip()[:300]
        raise ValueError(f"Argus journal transfer failed for {source}: {detail}")
    try:
        result = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise ValueError(f"Argus returned invalid journal result for {source}") from error
    if result.get("sha256") != hashlib.sha256(data).hexdigest():
        raise ValueError(f"Argus journal hash mismatch for {source}")
    return result


def lynx_export():
    """Return a pinned-SSH snapshot, or None while Lynx is offline/unmigrated."""
    person = contact_book.get("Lynx")
    if not person or not person["ip"]:
        return None
    path = SOURCES["Lynx"]
    quoted = shlex.quote(path)
    command = (f"if [ -f {quoted} ]; then "
               f"python3 -c {shlex.quote('import os; print(os.stat(' + repr(path) + ').st_mtime_ns)')}"
               f" && python3 /usr/local/lib/noobia/autonomy/journal_db.py export; "
               "else printf 'PENDING\\n'; fi")
    argv = ssh_command(person["ip"], command)
    argv[-2:-2] = ["-p", "2222"]
    try:
        completed = subprocess.run(argv, capture_output=True, timeout=25, check=False)
    except subprocess.TimeoutExpired:
        return None
    if completed.returncode == 255:
        return None
    if completed.returncode:
        detail = completed.stderr.decode(errors="replace").strip()[:300]
        raise ValueError(f"Lynx journal export failed: {detail}")
    if completed.stdout == b"PENDING\n":
        return None
    try:
        first, data = completed.stdout.split(b"\n", 1)
        mtime_ns = int(first)
        payload = json.loads(data)
    except (ValueError, json.JSONDecodeError) as error:
        raise ValueError("Lynx returned invalid journal export") from error
    if payload.get("format") != "noobia-journal-v1" or not isinstance(payload.get("entries"), list):
        raise ValueError("Lynx returned invalid journal format")
    return data, mtime_ns


def sync():
    results = []
    for source, relative_path in SOURCES.items():
        if source == "Lynx":
            exported = lynx_export()
            if exported is None:
                results.append({"source": "Lynx", "status": "unavailable"})
                continue
            data, mtime_ns = exported
        else:
            path = NOOBIA / relative_path
            data = journal_db.export(path)
            mtime_ns = path.stat().st_mtime_ns
        results.append(transfer(source, data, mtime_ns))
    return results


def main(argv=None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    try:
        print(json.dumps(sync(), sort_keys=True))
        return 0
    except (OSError, ValueError) as error:
        print(f"argus-journal-sync: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
