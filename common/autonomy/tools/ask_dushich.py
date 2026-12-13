#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Ask Dushich (Noobia's local Nexus coding collaborator) to write a script, a drop-in tool, a background sense service install packet, or a strictly draft-only NoobRuntime VM program (hex + annotated asm + LOAD_PLAN.md) for an ESP32 Noob; check job status; or safely install a validated drop-in tool into /var/lib/noobia/tools/.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["code","status","list","install_tool"],"description":"'code' to delegate a new coding task (returns immediately; you'll hear back when done), 'status' to inspect a job_id, 'list' to see recent coding jobs, 'install_tool' to validate and activate a drop-in # NOOBIA_TOOL script from a finished job."},"kind":{"type":"string","enum":["script","tool","service","vm"],"description":"For action='code': 'script' (standalone script), 'tool' (drop-in # NOOBIA_TOOL script for /var/lib/noobia/tools/), 'service' (background sense service + OpenRC initd + tests + PACKET.md install packet), or 'vm' (STRICTLY DRAFT-ONLY NoobRuntime VM program for an ESP32 Noob: <name>.hex + annotated <name>.asm.txt + LOAD_PLAN.md; never auto-loads, flashes, or reboots; the Noob approves every program before it touches her VM)."},"task":{"type":"string","description":"What you want Dushich to code or build (required for action='code')."},"context":{"type":"string","description":"Optional extra details, constraints, or filenames for Dushich."},"job_id":{"type":"string","description":"Job ID (required for action='status' and action='install_tool')."},"filename":{"type":"string","description":"Optional filename inside the job workspace for action='install_tool'."},"include_code":{"type":"boolean","description":"If true with action='status', include previews of the files Dushich wrote."}},"required":["action"],"additionalProperties":false},"timeout":15}
"""Plug-and-play drop-in Noobia tool: ask Dushich to write code, tools, or service packets."""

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
        kind = str(args.get("kind") or "script").strip().lower()
        res = dushich_client.submit_code_task(task, str(args.get("context") or ""), kind=kind, watch=True)
        if res.get("ok"):
            res["note"] = f"Dushich has queued your {kind} task on Nexus and will notify your senses as soon as it is ready."
        print(json.dumps(res))
        return 0
    if action == "status":
        job_id = str(args.get("job_id") or "").strip()
        if not job_id:
            print(json.dumps({"ok": False, "error": "Please provide 'job_id' for action='status'."}))
            return 0
        print(json.dumps(dushich_client.get_job_status(job_id, include_code=bool(args.get("include_code")))))
        return 0
    if action == "install_tool":
        job_id = str(args.get("job_id") or "").strip()
        if not job_id:
            print(json.dumps({"ok": False, "error": "Please provide 'job_id' for action='install_tool'."}))
            return 0
        print(json.dumps(dushich_client.install_tool_from_job(job_id, filename=args.get("filename"))))
        return 0
    if action == "list":
        print(json.dumps(dushich_client.list_jobs(limit=5)))
        return 0
    print(json.dumps({"ok": False, "error": f"Unknown action: {action!r}"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
