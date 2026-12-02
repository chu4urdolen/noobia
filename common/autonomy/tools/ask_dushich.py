#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Ask Dushich (Noobia's local Nexus coding collaborator) to write code, scripts, or tools for you asynchronously, or check the status/result of a coding job.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["code","status","list"],"description":"'code' to delegate a new coding task to Dushich (returns immediately; you'll hear back when done), 'status' to inspect a job_id, 'list' to see your recent coding jobs."},"task":{"type":"string","description":"What you want Dushich to code or build (required for action='code')."},"context":{"type":"string","description":"Optional extra details, constraints, or filenames for Dushich."},"job_id":{"type":"string","description":"Job ID to check (required for action='status')."},"include_code":{"type":"boolean","description":"If true with action='status', include previews of the files Dushich wrote."}},"required":["action"],"additionalProperties":false},"timeout":15}
"""Plug-and-play drop-in Noobia tool: ask Dushich to write code for any Noob."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

for _p in ("/usr/local/lib/noobia/autonomy", str(Path(os.environ.get("NOOBIA", "/noobia")) / "common" / "autonomy")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import dushich_client  # type: ignore


def main() -> int:
    try:
        args = json.loads(sys.stdin.read(8192) or "{}")
    except (OSError, ValueError):
        args = {}
    action = str(args.get("action") or "list").strip().lower()
    if action == "code":
        task = str(args.get("task") or "").strip()
        if not task:
            print(json.dumps({"ok": False, "error": "Please provide a 'task' describing what you want Dushich to code."}))
            return 0
        res = dushich_client.submit_code_task(task, str(args.get("context") or ""), watch=True)
        if res.get("ok"):
            res["note"] = "Dushich has queued your coding task on Nexus and will notify your senses as soon as it is ready."
        print(json.dumps(res))
        return 0
    if action == "status":
        job_id = str(args.get("job_id") or "").strip()
        if not job_id:
            print(json.dumps({"ok": False, "error": "Please provide 'job_id' for action='status'."}))
            return 0
        print(json.dumps(dushich_client.get_job_status(job_id, include_code=bool(args.get("include_code")))))
        return 0
    if action == "list":
        print(json.dumps(dushich_client.list_jobs(limit=5)))
        return 0
    print(json.dumps({"ok": False, "error": f"Unknown action: {action!r}"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
