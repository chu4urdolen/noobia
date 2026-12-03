#!/usr/bin/env python3
"""Read-only probe: which conversation files do the processes in some tmux sessions hold open?

Self-contained (standard library only) so the same file runs on Nexus and, sent over SSH
on stdin, on another Noob's machine (Argus). Prints one JSON object:

  {"host": ..., "boot_id": ..., "panes": [{"session", "pane", "pid", "in_mode", "command",
   "pids": [...], "files": {path: mtime}}]}

`files` holds only paths that name a conversation: Codex thread-writer locks and rollouts,
Antigravity presence locks, and Claude Code's per-process session files.

Usage: probe.py [--socket NAME] [--prefix PREFIX] [--claude-dir DIR ...]
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import socket
import subprocess

INTERESTING = re.compile(r"(/thread-writer-locks/[0-9a-f-]{36}\.lock$"
                         r"|/rollout-[^/]*\.jsonl$"
                         r"|/antigravity-cli/presence/[0-9a-f-]{36}\.lock$)")


def children_map() -> dict[int, list[int]]:
    children: dict[int, list[int]] = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = stat.read_text().rsplit(")", 1)[1].split()
            children.setdefault(int(fields[1]), []).append(int(stat.parent.name))
        except (OSError, IndexError, ValueError):
            continue
    return children


def tree(root: int, children: dict[int, list[int]]) -> list[int]:
    seen, todo = [], [root]
    while todo:
        pid = todo.pop()
        if pid in seen:
            continue
        seen.append(pid)
        todo.extend(children.get(pid, []))
    return seen


def held_files(pids: list[int], claude_dirs: list[str]) -> dict[str, float]:
    found: dict[str, float] = {}
    for pid in pids:
        for base in claude_dirs:  # Claude Code: <config>/sessions/<pid>.json names the live session
            path = Path(base) / "sessions" / f"{pid}.json"
            if path.is_file():
                try:
                    found[str(path)] = path.stat().st_mtime
                except OSError:
                    pass
        try:
            fds = list(Path(f"/proc/{pid}/fd").iterdir())
        except OSError:
            continue
        for fd in fds:
            try:
                target = os.readlink(fd)
            except OSError:
                continue
            if target not in found and INTERESTING.search(target):
                try:
                    found[target] = os.stat(target).st_mtime
                except OSError:
                    continue
    return found


def panes(sock: str | None, prefix: str) -> list[dict]:
    args = ["tmux"] + (["-L", sock] if sock else []) + [
        "list-panes", "-a", "-F", "#{session_name}\t#{pane_id}\t#{pane_pid}\t#{pane_in_mode}\t#{pane_current_command}"]
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 5 and parts[0].startswith(prefix) and parts[2].isdigit():
            rows.append({"session": parts[0], "pane": parts[1], "pid": int(parts[2]),
                         "in_mode": parts[3] == "1", "command": parts[4]})
    return rows


def probe(sock: str | None, prefix: str, claude_dirs: list[str]) -> dict:
    rows = panes(sock, prefix)
    kids = children_map() if rows else {}
    for row in rows:
        row["pids"] = tree(row["pid"], kids)
        row["files"] = held_files(row["pids"], claude_dirs)
    try:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        boot = ""
    return {"host": socket.gethostname(), "boot_id": boot, "panes": rows}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--socket", default=None)
    parser.add_argument("--prefix", default="")
    parser.add_argument("--claude-dir", action="append", default=[])
    args = parser.parse_args(argv)
    print(json.dumps(probe(args.socket, args.prefix, args.claude_dir)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
