"""Who can talk to Dushich, and where each agent's pieces live.

One row per cloud agent. The bridge, MCP adapter, and helper threads read this
table instead of hard-coding an agent, so adding an agent means adding a row
(and, for a new CLI, a transcript reader).
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
HOME = Path(os.environ.get("HOME", "/home/aria"))
DUSHICH_CODING = NOOBIA / "dushich/coding"
STATE = HOME / ".codex/dushich-bridge"          # shared helper/explore state
TASK_RUNS = DUSHICH_CODING / "private/codex/task-runs"

# Helper mirrors follow only the conversation each agent has open in its Nexus Forge
# terminal (Noob, 2026-12-02). Before this, every conversation ever collected was replayed
# to the end: Aria's 327 MB October conversation kept Qwen busy for 10 days after it ended.
MIRROR_CATCHUP_EVENTS = 200  # a conversation opened again starts from its last 200 events


def forge_open_files(agent_key: str, pattern: str) -> set[str]:
    """Files matching `pattern` (a regex) held open by the processes in the agent's Forge
    tmux sessions (``noobia-<agent>-*``): exactly the conversation on its Forge screen."""
    import re
    import subprocess
    try:
        panes = subprocess.run(["tmux", "list-panes", "-a", "-F", "#{session_name} #{pane_pid}"],
                               capture_output=True, text=True, timeout=5).stdout.split("\n")
    except (OSError, subprocess.SubprocessError):
        return set()
    roots = {int(pid) for line in panes if line.startswith(f"noobia-{agent_key}-")
             for pid in line.split()[1:2] if pid.isdigit()}
    if not roots:
        return set()
    children: dict[int, list[int]] = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = stat.read_text().rsplit(")", 1)[1].split()
            children.setdefault(int(fields[1]), []).append(int(stat.parent.name))
        except (OSError, IndexError, ValueError):
            continue
    found, todo, wanted = set(), list(roots), re.compile(pattern)
    while todo:
        pid = todo.pop()
        todo.extend(children.get(pid, []))
        try:
            for fd in Path(f"/proc/{pid}/fd").iterdir():
                try:
                    target = os.readlink(fd)
                except OSError:
                    continue
                if wanted.search(target):
                    found.add(target)
        except OSError:
            continue
    return found


def skip_old_backlog(state: dict, keep=MIRROR_CATCHUP_EVENTS) -> int:
    """Move `sent` up so at most `keep` unsent events remain; returns how many were skipped."""
    behind = state.get('events', 0) - state.get('sent', 0)
    if behind <= keep:
        return 0
    skipped = behind - keep
    state['sent'] = state['events'] - keep
    state['sent_chars'] = 0
    state['skipped'] = state.get('skipped', 0) + skipped
    return skipped


@dataclass(frozen=True)
class Agent:
    key: str             # command-line name: aria, banshee, gwyn
    name: str            # how Dushich and the human see the agent
    home: Path           # /noobia/<agent>
    files_root: Path     # files the agent may attach to a handoff
    session_env: str     # environment variable holding the launcher session ID
    conversation_env: str
    transcript: str      # module that reads the CLI's visible dialogue
    helper: str          # module that answers dushich_ask
    ask_timeout: int     # seconds; the first question in a long conversation is slow

    @property
    def task_runs(self) -> Path:
        return self.home / "private/task-runs"

    @property
    def launcher(self) -> Path:
        return self.home / "launch"

    @property
    def review_status(self) -> str:
        return f"needs_{self.key}"


AGENTS = {
    "banshee": Agent("banshee", "Banshee", NOOBIA / "banshee", NOOBIA / "banshee",
                     "NOOBIA_BANSHEE_SESSION", "NOOBIA_BANSHEE_CONVERSATION_ID",
                     "transcript_antigravity", "helper_banshee", 200),
    "gwyn": Agent("gwyn", "Gwyn", NOOBIA / "gwyn-app-nub", NOOBIA / "gwyn-app-nub",
                  "NOOBIA_GWYN_SESSION", "NOOBIA_GWYN_CONVERSATION_ID",
                  "transcript_claude", "helper_gwyn", 400),
}
# Aria's Codex bridge (aria/dushich-bridge) predates this table and keeps its
# own engine; mcp.py drives it through its command line.
ARIA = NOOBIA / "aria"


def get(key: str) -> Agent:
    try:
        return AGENTS[key]
    except KeyError:
        raise ValueError(f"Unknown agent {key!r}; known: {', '.join(AGENTS)}") from None
