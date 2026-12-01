#!/usr/bin/env python3
"""Send Forge's public changes feed to Argus over pinned SSH, on demand."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from argus_forge_feed import MAX_FEED_BYTES, aware_utc, parse_feed


NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
FORGE_DB = NOOBIA / "common/bin/forge-db"
REMOTE_HISTORY = NOOBIA / "argus/tools/argus_history.py"
REMOTE_SUMMARY = NOOBIA / "argus/tools/argus_archive_summary.py"
DEFAULT_SINCE = "1970-01-01T00:00:00+00:00"


def sync(since):
    since_utc = aware_utc(since, "since")
    if since_utc is None:
        raise ValueError("since is required")
    try:
        exported = subprocess.run(
            [str(FORGE_DB), "--json", "changes", "--since", since_utc,
             "--include-archived"],
            capture_output=True, timeout=30, check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError("forge-db export timed out") from error
    if exported.returncode:
        detail = exported.stderr.decode("utf-8", errors="replace").strip()[:300]
        raise ValueError(f"forge-db export failed: {detail}")
    if len(exported.stdout) > MAX_FEED_BYTES:
        raise ValueError("Forge export exceeds 5 MiB limit")
    digest, records = parse_feed(exported.stdout)
    command = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
               "-o", "ConnectTimeout=5", "argus", "python3", str(REMOTE_HISTORY),
               "capture-forge", "--since", since_utc]
    try:
        delivered = subprocess.run(command, input=exported.stdout, capture_output=True,
                                   timeout=30, check=False)
    except subprocess.TimeoutExpired as error:
        raise ValueError("Argus Forge import timed out") from error
    if delivered.returncode:
        detail = delivered.stderr.decode("utf-8", errors="replace").strip()[:300]
        raise ValueError(f"Argus Forge import failed: {detail}")
    try:
        result = json.loads(delivered.stdout)
    except json.JSONDecodeError as error:
        raise ValueError("Argus returned invalid JSON") from error
    if result.get("sha256") != digest:
        raise ValueError("Argus Forge export hash mismatch")
    # The inclusive export contains exact archived notes, while the ordinary
    # export identifies active IDs. Keep both sources intact on Nexus.
    try:
        active = subprocess.run(
            [str(FORGE_DB), "--json", "changes", "--since", since_utc],
            capture_output=True, timeout=30, check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise ValueError("Forge active-note export timed out") from error
    if active.returncode:
        detail = active.stderr.decode("utf-8", errors="replace").strip()[:300]
        raise ValueError(f"Forge active-note export failed: {detail}")
    _, active_records = parse_feed(active.stdout)
    inclusive_notes = {int(row["source_id"]): row["content_sha256"]
                       for row in records if row["kind"] == "note"}
    active_notes = {int(row["source_id"]): row["content_sha256"]
                    for row in active_records if row["kind"] == "note"}
    if any(inclusive_notes.get(note_id) != sha for note_id, sha in active_notes.items()):
        raise ValueError("Forge changed between inclusive and active exports; retry")
    archived = [{"id": note_id, "sha256": sha}
                for note_id, sha in sorted(inclusive_notes.items())
                if note_id not in active_notes]
    manifest = json.dumps({"export_sha256": digest, "archived": archived},
                          sort_keys=True, separators=(",", ":")).encode()
    summary_command = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
                       "-o", "ConnectTimeout=5", "argus", "python3", str(REMOTE_SUMMARY),
                       "capture"]
    try:
        summary_result = subprocess.run(summary_command, input=manifest,
                                        capture_output=True, timeout=30, check=False)
    except subprocess.TimeoutExpired as error:
        raise ValueError("Argus Forge archive summary timed out") from error
    if summary_result.returncode:
        detail = summary_result.stderr.decode("utf-8", errors="replace").strip()[:300]
        raise ValueError(f"Argus Forge archive summary failed: {detail}")
    try:
        summary = json.loads(summary_result.stdout)
    except json.JSONDecodeError as error:
        raise ValueError("Argus returned invalid archive summary result") from error
    archive_digest = hashlib.sha256(json.dumps(archived, sort_keys=True,
                                               separators=(",", ":")).encode()).hexdigest()
    if summary.get("note_count") != len(archived) or \
            summary.get("source_digest") != archive_digest:
        raise ValueError("Argus archive summary verification mismatch")
    result["archive_summary"] = summary
    result["rows_validated"] = len(records)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", default=DEFAULT_SINCE)
    args = parser.parse_args(argv)
    try:
        print(json.dumps(sync(args.since), ensure_ascii=False, sort_keys=True))
        return 0
    except (OSError, ValueError) as error:
        print(f"argus-forge-sync: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
