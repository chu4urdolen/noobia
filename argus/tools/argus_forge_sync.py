#!/usr/bin/env python3
"""Send Argus the archived Forge notes he has not had yet, over pinned SSH, on demand."""

import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from zoneinfo import ZoneInfo

from argus_forge_feed import MAX_FEED_BYTES, aware_utc, parse_feed


NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
FORGE_DB = NOOBIA / "common/bin/forge-db"
REMOTE_HISTORY = NOOBIA / "argus/tools/argus_history.py"
REMOTE_SUMMARY = NOOBIA / "argus/tools/argus_archive_summary.py"
DEFAULT_SINCE = "1970-01-01T00:00:00+00:00"
SENT = NOOBIA / "argus/private/forge-archive-sent.json"   # note id -> sha256 already with Argus


def _run(command, what, data=None):
    try:
        done = subprocess.run(command, input=data, capture_output=True, timeout=60, check=False)
    except subprocess.TimeoutExpired as error:
        raise ValueError(f"{what} timed out") from error
    if done.returncode:
        detail = done.stderr.decode("utf-8", errors="replace").strip()[:300]
        raise ValueError(f"{what} failed: {detail}")
    return done.stdout


def _argus(tool, *arguments, data=None, what):
    command = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
               "-o", "ConnectTimeout=5", "argus", "python3", str(tool), *arguments]
    out = _run(command, what, data)
    try:
        return json.loads(out)
    except json.JSONDecodeError as error:
        raise ValueError(f"{what}: Argus returned invalid JSON") from error


def load_sent(path):
    try:
        sent = json.loads(Path(path).read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ValueError(f"cannot read {path}: {error}") from error
    return {str(k): v for k, v in sent.items()}


def save_sent(path, sent):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(sent, sort_keys=True))
    os.replace(temporary, path)


def local_day(stamp):
    return datetime.fromisoformat(stamp).astimezone(ZoneInfo("Europe/Sofia")).date().isoformat()


def sync(since=DEFAULT_SINCE, sent_path=None):
    """Send Argus the archived Forge notes he has not had yet, and nothing else (Tom, 2026-12-09):
    a note reaches his history once its facts are merged into a spec. Live notes, the atlas and the
    project rows are not his. Returns the local days the new notes belong to, for their ledgers."""
    aware_utc(since, "since")      # kept for the command line; the archive needs no time cursor
    sent_path = Path(sent_path or SENT)
    archive = _run([str(FORGE_DB), "--json", "archive-feed"], "forge-db archive export")
    _, records = parse_feed(archive)
    every = {row["source_id"]: row for row in records if row["kind"] == "note"}
    sent = load_sent(sent_path)
    new = [row for key, row in sorted(every.items(), key=lambda item: int(item[0]))
           if sent.get(key) != row["content_sha256"]]
    result = {"archived_notes": len(every), "new_notes": len(new), "days": []}
    if not new:
        return result
    feed = json.dumps({"paths": [], "projects": [], "notes": [row["raw_record"] for row in new]},
                      ensure_ascii=False, sort_keys=True).encode("utf-8")
    if len(feed) > MAX_FEED_BYTES:
        raise ValueError("Forge export exceeds 5 MiB limit")
    digest, checked = parse_feed(feed)
    delivered = _argus(REMOTE_HISTORY, "capture-forge", "--since", DEFAULT_SINCE, data=feed,
                       what="Argus Forge import")
    if delivered.get("sha256") != digest:
        raise ValueError("Argus Forge export hash mismatch")
    # The overview still covers the whole archive; Argus checks every listed note against what he holds.
    archived = [{"id": int(key), "sha256": row["content_sha256"]}
                for key, row in sorted(every.items(), key=lambda item: int(item[0]))]
    manifest = json.dumps({"export_sha256": digest, "archived": archived},
                          sort_keys=True, separators=(",", ":")).encode()
    summary = _argus(REMOTE_SUMMARY, "capture", data=manifest, what="Argus Forge archive summary")
    archive_digest = hashlib.sha256(json.dumps(archived, sort_keys=True,
                                               separators=(",", ":")).encode()).hexdigest()
    if summary.get("note_count") != len(archived) or summary.get("source_digest") != archive_digest:
        raise ValueError("Argus archive summary verification mismatch")
    for row in checked:
        sent[row["source_id"]] = row["content_sha256"]
    save_sent(sent_path, sent)
    result.update(delivered)
    result["archive_summary"] = summary
    result["days"] = sorted({local_day(row["occurred_at"]) for row in checked})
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
