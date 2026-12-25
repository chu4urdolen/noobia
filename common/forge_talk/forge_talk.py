#!/usr/bin/env python3
"""Forge talk: which conversation each Noob has open, and one-way messages into it.

A message goes in on the same channel as Noob's own words, as `<Name>: <text>`:
- Aria, Banshee, Gwyn, Solo Dushich: typed into the agent's live terminal on the Forge
  (its tmux pane), exactly as if Noob typed it;
- Lynx: her chat channel (`CHAT: <Name>: <text>` on her agent queue, plus her chat screen);
- Argus: an interactive Codex in tmux on his Pi if there is one, else his Nexus-page chat.

The conversation detector reads evidence the CLIs themselves keep while a conversation is
open: Codex thread-writer locks, Antigravity presence locks, Claude Code's per-process
session file. `presence_service.py` runs it continuously and debounces it into
~/.local/state/noobia/forge-presence.json; `forge-who` and `forge-say` read that.
"""

from __future__ import annotations

import base64
import hashlib
from contextlib import closing
import fcntl
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import subprocess
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
HOME = Path(os.environ.get("HOME", "/home/aria"))
HERE = Path(__file__).resolve().parent
STATE_DIR = Path(os.environ.get("FORGE_TALK_STATE", HOME / ".local/state/noobia"))
PRESENCE_FILE = STATE_DIR / "forge-presence.json"
TALK_DB = STATE_DIR / "forge-talk.db"
FRESH_S = 15             # presence older than this is not trusted for routing
ARGUS_PAGE_FRESH_S = 90  # Argus's chat page counts as open while it renews its heartbeat this often
ARGUS_INTERIM_TURN_S = 15 * 60  # until the page writes that heartbeat: a chat turn this recent counts as open
KEYBOARD_IDLE_S = 10     # nobody may have typed into the target terminal for this long
QUEUE_LATE_S = 30 * 60    # after this a waiting message arrives with its date; only a Council's is dropped (Tom, 2026-12-25: no letter may get lost)
HELD_EXPIRE_S = 14 * 86400   # held mail for a Noob who is away waits this long (Lynx's wish, LNX-20)
HELD_RETRY_S = 60            # a Noob who is back but not reachable yet is tried again after this
_held_tried: dict[str, float] = {}
PROMPT_MARKS = ("\u203a", "\u276f", ">")   # Codex, Claude Code, Antigravity input prompts
POEM_MARK = re.compile(r"\[poem(?:\s*#\d+)?\]", re.I)   # exactly [Poem] or [Poem #3], not "[Poems tool]"
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


@dataclass(frozen=True)
class Noob:
    key: str
    name: str
    kind: str                       # codex | claude | agy | lynx | argus | iris
    prefix: str = ""                # tmux session prefix
    socket: str | None = None       # tmux -L socket (None = default)
    home: Path | None = None        # CLI state dir (CODEX_HOME, CLAUDE_CONFIG_DIR, antigravity-cli)
    aliases: tuple = field(default_factory=tuple)

    @property
    def remote(self) -> bool:
        return self.kind in ("lynx", "argus", "iris")


NOOBS = {n.key: n for n in (
    Noob("aria", "Aria", "codex", "noobia-aria-", None, HOME / ".codex"),
    Noob("banshee", "Banshee", "agy", "noobia-banshee-", None, HOME / ".gemini/antigravity-cli"),
    Noob("gwyn", "Gwyn", "claude", "noobia-gwyn-", None, NOOBIA / "gwyn-app-nub/private/claude",
         ("gwyn app nub", "gwyn-app-nub")),
    Noob("dushich", "Dushich", "codex", "noobia-dushich-solo-", "dushich-clean",
         NOOBIA / "dushich/solo/private/codex", ("solo", "solo dushich")),
    Noob("lynx", "Lynx", "lynx"),
    Noob("argus", "Argus", "argus"),
    Noob("iris", "Iris", "iris", aliases=("iris-1",)),
)}


def find(name: str) -> Noob:
    key = (name or "").strip().lower()
    for noob in NOOBS.values():
        if key == noob.key or key in noob.aliases:
            return noob
    raise ValueError(f"Unknown Noob {name!r}; Forge talk knows: {', '.join(n.name for n in NOOBS.values())}")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _run(args, timeout=10, input=None) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, input=input, check=False)


# -- local detection ---------------------------------------------------------------------------
def _probe_local(noob: Noob) -> dict:
    sys.path.insert(0, str(HERE))
    import probe
    claude = [str(noob.home)] if noob.kind == "claude" else []
    return probe.probe(noob.socket, noob.prefix, claude)


_CONTENT_SEEN: set[tuple[str, str]] = set()


def has_content(noob: Noob, cid: str, hints: dict | None = None) -> bool:
    """True once the conversation holds at least one message. An empty prompt (a fresh Codex
    thread, a new Antigravity conversation, a cleared Claude session) is not a conversation."""
    if (noob.key, cid) in _CONTENT_SEEN:
        return True
    ok = False
    if noob.kind == "codex":      # Codex writes the rollout only when the first turn starts
        ok = any(cid in path for path in (hints or {}) if "/rollout-" in path) or \
            bool(transcript_for(noob, {"conversation_id": cid}))
    elif noob.kind == "agy":
        db_path = noob.home / "conversations" / f"{cid}.db"
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2)
            ok = conn.execute("SELECT count(*) FROM steps").fetchone()[0] > 0
            conn.close()
        except sqlite3.Error:
            ok = False
    elif noob.kind == "claude":
        path = transcript_for(noob, {"conversation_id": cid})
        try:
            ok = bool(path) and b'"type":"user"' in path.read_bytes()[:4_000_000]
        except OSError:
            ok = False
    else:
        ok = True                 # remote CLIs: the remote probe decides
    if ok:
        _CONTENT_SEEN.add((noob.key, cid))
    return ok


def interpret(noob: Noob, snap: dict, content=None) -> dict:
    """Turn a probe snapshot into {online, conversation_id, pane, ...} for one local-style CLI."""
    panes = snap.get("panes") or []
    base = {"noob": noob.name, "key": noob.key, "cli": noob.kind, "route": "tmux",
            "socket": noob.socket, "host": snap.get("host")}
    if not panes:
        return {**base, "online": False, "conversation_id": None, "detail": "no Forge terminal running"}
    best = None   # (rank, mtime, conversation_id, pane, extra)
    for pane in panes:
        files = pane.get("files") or {}
        for path, mtime in files.items():
            cid, rank, extra = None, 0, {}
            if noob.kind in ("codex", "argus") and "/thread-writer-locks/" in path:
                cid, rank = Path(path).stem, 2
            elif noob.kind in ("codex", "argus") and "/rollout-" in path:
                m = UUID_RE.findall(path)
                cid, rank, extra = (m[-1] if m else None), 1, {"transcript": path}
            elif noob.kind == "agy" and "/presence/" in path:
                cid, rank = Path(path).stem, 2
            elif noob.kind == "claude" and path.endswith(".json") and "/sessions/" in path:
                try:
                    data = json.loads(Path(path).read_text())
                except (OSError, ValueError):
                    continue
                cid, rank = data.get("sessionId"), 2
                mtime = (data.get("updatedAt") or mtime * 1000) / 1000
                extra = {"status": data.get("status")}
            if not cid or not UUID_RE.fullmatch(cid):
                continue
            key = (rank, mtime)
            if best is None or key > best[0]:
                best = (key, cid, pane, extra)
    sessions = sorted({p["session"] for p in panes})
    if best is None:
        return {**base, "online": True, "conversation_id": None, "session": sessions[-1],
                "pane": panes[0]["pane"], "detail": "terminal is open but no conversation is (CLI still starting, or between conversations)"}
    (_, mtime), cid, pane, extra = best
    content = content or has_content
    if extra.get("transcript") and cid not in extra["transcript"]:
        extra = {k: v for k, v in extra.items() if k != "transcript"}
    if not content(noob, cid, pane.get("files")):
        return {**base, "online": True, "conversation_id": None, "empty_conversation": cid,
                "session": pane["session"], "pane": pane["pane"],
                "detail": "a new, empty conversation is on screen: nothing has been said in it yet"}
    detail = f"{noob.kind} conversation held open in {pane['session']}"
    if len(sessions) > 1:
        detail += f" (+{len(sessions) - 1} more session)"
    return {**base, "online": True, "conversation_id": cid, "session": pane["session"], "pane": pane["pane"],
            "in_mode": pane.get("in_mode", False), "evidence_mtime": round(mtime, 3), "detail": detail, **extra}


# -- remote detection --------------------------------------------------------------------------
def lynx_ssh(command: str) -> list[str]:
    sys.path.insert(0, str(NOOBIA / "lynx/tools"))
    from lynx_wifi_v19_contact import ssh_command  # pinned host key, key-only
    argv = ssh_command(os.environ.get("LYNX_IP", "192.168.100.107"), command)
    argv[-2:-2] = ["-p", os.environ.get("LYNX_SSH_PORT", "2222")]
    return argv


# Keep both mailboxes outside NOOBS. Membership would probe a conversation on
# Syra and change who can receive messages and take a Council seat.
ROSE_OUTBOX = Noob("rose", "Rose", "syra")


SYRA_INBOX = "Rose on Syra"
ROSE_WRITES = Noob("rose", SYRA_INBOX, "syra")          # the same Rose as ROSE_OUTBOX, by the name her letters to Chiron carry
CHIRON_ROSE = ("rose", "rose at chiron", "rose on chiron")
SYRA_PUT = "/noobia/rose_tools/forge_talk/forge_inbox.py"


def syra_ssh(command: str) -> list[str]:
    """Boot checks and both Forge mailboxes. Rose's letters take their own route."""
    return ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=5",
            "rose", 'test "$(hostname)" = syra && ' + command]


ARGUS_SSH = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=5", "argus"]
LYNX_PROBE = ("b=$(cat /proc/sys/kernel/random/boot_id); w=0; pgrep -f 'lynx-agent-worke[r]' >/dev/null && w=1; "
              "q=0; [ -d /var/lib/lynx-agent/jobs ] && q=1; echo \"LYNX $b $w $q\"")


# A new SSH login to Iris's NanoPi takes 12-35 s over her Wi-Fi tunnel, longer than our limits; a command on
# an open connection takes 0.3-3 s (measured 2026-12-17). The presence service keeps one open for everybody.
IRIS_LINK = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "noobia-iris-ssh"
_iris_master: subprocess.Popen | None = None


def keep_iris_link() -> str:
    """Open the shared connection if it is down; returns 'up', 'connecting' or 'started'. Never waits for it.
    Only the presence service calls this. Keepalives close a hung link after ~2 min, then it is reopened."""
    global _iris_master
    if _iris_master is not None and _iris_master.poll() is None:
        return "up" if IRIS_LINK.exists() else "connecting"
    argv = iris_ssh("")[:-1]
    argv[argv.index("ControlMaster=no")] = "ControlMaster=yes"
    argv[argv.index("ConnectTimeout=5")] = "ConnectTimeout=60"
    IRIS_LINK.unlink(missing_ok=True)      # our master is gone, so a socket left here is dead
    _iris_master = subprocess.Popen(argv[:1] + ["-N", "-o", "ServerAliveInterval=20", "-o", "ServerAliveCountMax=6"]
                                    + argv[1:], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
    return "started"


IRIS_CABLE = "10.42.77.28"


def _port_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def iris_ssh(command: str) -> list[str]:
    """Pinned SSH to Iris-1's NanoPi Neo host (production: reverse SSH tunnel 127.0.0.1:2222
    over Iris's ESP32 USB Wi-Fi NAT, pinned via HostKeyAlias=10.42.77.28; ETH 10.42.77.28:22
    is debug/rescue only via IRIS_NEO_HOST / IRIS_NEO_PORT, or by itself while the tunnel is
    down and the cable is in: each restart of her ESP32 closes the tunnel for a minute or more)."""
    host = os.environ.get("IRIS_NEO_HOST", "iris@127.0.0.1")
    port = os.environ.get("IRIS_NEO_PORT", "2222")
    if not {"IRIS_NEO_HOST", "IRIS_NEO_PORT"} & set(os.environ) and not _port_open("127.0.0.1", 2222) \
            and _port_open(IRIS_CABLE, 22):
        host, port = f"iris@{IRIS_CABLE}", "22"
    alias = os.environ.get("IRIS_NEO_HOST_KEY_ALIAS", "10.42.77.28")
    key = os.environ.get("IRIS_NEO_SSH_KEY", str(HOME / ".ssh/noobia_neo"))
    argv = [
        "ssh", "-i", key, "-p", port,
        "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
        "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=5",
        "-o", "ControlMaster=no", "-o", f"ControlPath={IRIS_LINK}",   # shared if open, else a new login
    ]
    if alias:
        argv += ["-o", f"HostKeyAlias={alias}"]
    argv += [host, command]
    return argv


IRIS_PROBE = (
    "b=$(cat /proc/sys/kernel/random/boot_id); "
    # [r]: without the brackets pgrep matched this probe's own shell, so she always seemed awake (2026-12-17)
    "w=0; pgrep -f 'iris-agent-worke[r]|autonomy/agent/worke[r][.]py' >/dev/null && w=1; "
    "j=\"${IRIS_JOBS_DIR:-}\"; "
    "if [ -z \"$j\" ]; then "
    "  for d in /home/iris/iris-noobia/jobs /var/lib/noobia/jobs /var/lib/iris-agent/jobs; do "
    "    [ -d \"$d\" ] && j=\"$d\" && break; "
    "  done; "
    "fi; "
    "q=0; [ -n \"$j\" ] && [ -d \"$j\" ] && q=1; "
    "echo \"IRIS $b $w $q\""
)


def detect_iris() -> dict:
    base = {"noob": "Iris", "key": "iris", "cli": "iris-agent", "route": "iris-chat", "host": "neo"}
    try:
        run = _run(iris_ssh(IRIS_PROBE), timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        return {**base, "online": False, "conversation_id": None, "detail": f"Iris (Neo) unreachable: {exc}"}
    m = re.search(r"^IRIS (\S+) ([01]) ([01])$", run.stdout, re.M)
    if run.returncode or not m:
        return {**base, "online": False, "conversation_id": None,
                "detail": "Iris (Neo) unreachable over SSH: " + (run.stderr.strip()[-160:] or f"exit {run.returncode}")}
    boot, worker, queue = m.group(1), m.group(2) == "1", m.group(3) == "1"
    if not (worker and queue):
        return {**base, "online": True, "conversation_id": None, "boot_id": boot,
                "detail": "Neo is up but Iris's agent worker is not running yet"}
    return {**base, "online": True, "conversation_id": f"agent-{boot[:8]}", "boot_id": boot,
            "detail": "Iris's agent is running on Neo; one persistent conversation (memory.db 'agent') for this boot"}


def detect_lynx() -> dict:
    base = {"noob": "Lynx", "key": "lynx", "cli": "lynx-agent", "route": "lynx-chat", "host": "lynx"}
    try:
        run = _run(lynx_ssh(LYNX_PROBE), timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        return {**base, "online": False, "conversation_id": None, "detail": f"Lynx unreachable: {exc}"}
    m = re.search(r"^LYNX (\S+) ([01]) ([01])$", run.stdout, re.M)
    if run.returncode or not m:
        return {**base, "online": False, "conversation_id": None,
                "detail": "Lynx unreachable over SSH: " + (run.stderr.strip()[-160:] or f"exit {run.returncode}")}
    boot, worker, queue = m.group(1), m.group(2) == "1", m.group(3) == "1"
    if not (worker and queue):
        return {**base, "online": True, "conversation_id": None, "boot_id": boot,
                "detail": "Lynx is up but her agent worker is not running"}
    # Lynx has one persistent conversation (memory.db key 'agent'); the ID names it for this boot.
    return {**base, "online": True, "conversation_id": f"agent-{boot[:8]}", "boot_id": boot,
            "detail": "her agent is running; one persistent conversation (memory.db 'agent') for this boot"}


ARGUS_EXTRA = r'''
import json as _j, os as _o, time as _t
_s = probe(None, "", [])
_s["panes"] = [p for p in _s["panes"] if any("/thread-writer-locks/" in f for f in p["files"])]
_c = "/noobia/argus/data/web_chat_open.json"   # written by the chat page while someone has it open
try:
    _d = _j.load(open(_c))
    _s["web_chat"] = {"session_id": _d.get("session_id"), "heartbeat": float(_d.get("heartbeat", 0)), "now": _t.time()}
except Exception:
    _s["web_chat"] = None
try:
    _f = "/noobia/argus/data/web_chat_session.json"
    _s["web_chat_turn"] = {"session_id": _j.load(open(_f)).get("session_id"), "mtime": _o.stat(_f).st_mtime, "now": _t.time()}
except Exception:
    _s["web_chat_turn"] = None
print(_j.dumps(_s))
'''


def detect_argus() -> dict:
    base = {"noob": "Argus", "key": "argus", "cli": "codex", "host": "argus"}
    script = (HERE / "probe.py").read_text().replace('if __name__ == "__main__":', "if False:") + ARGUS_EXTRA
    try:
        run = _run(ARGUS_SSH + ["python3", "-"], timeout=20, input=script)
        snap = json.loads(run.stdout.strip().splitlines()[-1]) if run.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as exc:
        snap, run = None, None
    if snap is None:
        err = (run.stderr.strip()[-160:] if run is not None else "") or "no answer"
        return {**base, "route": None, "online": False, "conversation_id": None, "detail": f"Argus unreachable over SSH: {err}"}
    base["boot_id"] = snap.get("boot_id")
    if snap["panes"]:
        found = interpret(Noob("argus", "Argus", "argus"), snap)
        found.update(base, route="argus-tmux", detail="interactive Codex in tmux on Argus")
        return found
    chat = snap.get("web_chat") or {}
    sid = chat.get("session_id")
    if sid and UUID_RE.fullmatch(sid) and chat["now"] - chat["heartbeat"] <= ARGUS_PAGE_FRESH_S:
        return {**base, "route": "argus-web-chat", "online": True, "conversation_id": sid,
                "detail": "his chat page is open (heartbeat " + str(int(chat["now"] - chat["heartbeat"])) + " s ago)"}
    turn = snap.get("web_chat_turn") or {}
    tid = turn.get("session_id")
    if tid and UUID_RE.fullmatch(tid):
        mins = max(0, int((turn["now"] - turn["mtime"]) / 60))
        return {**base, "route": "argus-web-chat", "online": True, "conversation_id": tid,
                "detail": f"last Argus chat session (last turn {mins} min ago; page open not required)"}
    if sid and UUID_RE.fullmatch(sid):
        return {**base, "route": "argus-web-chat", "online": True, "conversation_id": sid,
                "detail": "last Argus chat session"}
    return {**base, "route": None, "online": True, "conversation_id": None,
            "detail": "Argus is up but no previous chat session exists yet"}


def detect(noob: Noob) -> dict:
    try:
        if noob.kind == "lynx":
            found = detect_lynx()
        elif noob.kind == "argus":
            found = detect_argus()
        elif noob.kind == "iris":
            found = detect_iris()
        else:
            found = interpret(noob, _probe_local(noob))
    except Exception as exc:  # a detector must never take the service down
        found = {"noob": noob.name, "key": noob.key, "online": None, "conversation_id": None,
                 "error": f"{type(exc).__name__}: {exc}", "detail": "detector failed"}
    found["checked_at"] = now_iso()
    return found


# -- presence state (written by the service) ---------------------------------------------------
def read_presence(max_age: float = FRESH_S) -> dict | None:
    try:
        data = json.loads(PRESENCE_FILE.read_text())
    except (OSError, ValueError):
        return None
    if time.time() - data.get("heartbeat", 0) > max_age:
        return None
    return data


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text)
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def who(live: bool = False) -> dict:
    """Everyone's current conversation: from the service if fresh, else detected right now."""
    data = None if live else read_presence()
    if data:
        return {"source": "forge-presence service", **data}
    return {"source": "live detection (presence service not running or stale)",
            "noobs": {n.key: detect(n) for n in NOOBS.values()}}


# -- message log -------------------------------------------------------------------------------
class _ClosingConnection(sqlite3.Connection):
    """`with db() as conn:` commits (or rolls back) AND closes.

    Plain sqlite3 connections only commit on exit and stay open; the
    long-running presence service leaked one per call until it hit the
    1024 open-file limit (2026-12-04 14:12: no publishing, no delivery).
    """

    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


def db() -> sqlite3.Connection:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(TALK_DB, timeout=5, factory=_ClosingConnection)
    conn.execute("""CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY, at TEXT NOT NULL, sender TEXT NOT NULL, target TEXT NOT NULL,
        conversation_id TEXT, route TEXT, status TEXT NOT NULL, detail TEXT, text TEXT NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS outbox_seen (
        noob TEXT NOT NULL, id TEXT NOT NULL, at TEXT NOT NULL, result TEXT NOT NULL,
        PRIMARY KEY (noob, id))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS presence_changes (
        id INTEGER PRIMARY KEY, at TEXT NOT NULL, noob TEXT NOT NULL,
        old_conversation TEXT, new_conversation TEXT, detail TEXT)""")
    return conn


def log_message(sender, target, cid, route, status, detail, text) -> int:
    with db() as conn:
        return conn.execute("INSERT INTO messages (at, sender, target, conversation_id, route, status, detail, text)"
                            " VALUES (?,?,?,?,?,?,?,?)",
                            (now_iso(), sender, target, cid, route, status, detail, text)).lastrowid


def update_message(msg_id, status, detail) -> None:
    with db() as conn:
        conn.execute("UPDATE messages SET status = ?, detail = ? WHERE id = ?", (status, detail, msg_id))


# -- delivery ----------------------------------------------------------------------------------
def _tmux(found: dict, *args, input=None, ssh=None) -> subprocess.CompletedProcess:
    cmd = ["tmux"] + (["-L", found["socket"]] if found.get("socket") else []) + list(args)
    if ssh:
        import shlex
        return _run(ssh + [" ".join(shlex.quote(c) for c in cmd)], timeout=15, input=input)
    return _run(cmd, timeout=10, input=input)


ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
DIM = re.compile(r"\x1b\[2m.*?(?:\x1b\[0m|\x1b\[22m|$)")


def input_line(screen: str) -> str | None:
    """The text in the CLI's input box (placeholders, drawn dim, removed), or None if no box is visible."""
    lines = screen.rstrip("\n").split("\n")[-20:]
    for raw in reversed(lines):
        plain = ANSI.sub("", DIM.sub("", raw)).replace("\xa0", " ").strip()
        shown = ANSI.sub("", raw).replace("\xa0", " ").strip()
        for mark in PROMPT_MARKS:
            if shown.startswith(mark):
                return plain[len(mark):].strip() if plain.startswith(mark) else plain
    return None


OUT_OF_TOKENS = re.compile(r"usage limit|limit reached|quota (?:exceeded|exhausted)|RESOURCE_EXHAUSTED|out of credits", re.I)
# The CLIs' own wording, which an answer is unlikely to use (Codex's error lines start with \u25a0 instead).
BANNER = re.compile(r"hit your usage limit|limit reached\s*[\u2219\u00b7|]|RESOURCE_EXHAUSTED", re.I)
TRY_AGAIN = re.compile(r"(?:try again|resets?)(?: at| in)?\s+(.+?)(?:\.\s*$|$)", re.I | re.S)


def limit_is_over(why_not: str, noticed_at: float | None, now: float | None = None) -> bool:
    """True when a usage-limit notice names a reset time that has passed. A CLI resumed the next day still shows
    yesterday's notice last on its screen (Aria, 2026-12-21). Codex gives a bare time ("1:55 AM") when the reset is
    within a day: it means the first such time after the notice was written (`noticed_at`). Unsure means False."""
    m = re.search(r"until (?:(\w{3})\w* (\d+)(?:st|nd|rd|th)?,? (\d{4}),? )?(\d+:\d+ [AP]M)", why_not or "", re.I)
    if not m:
        return False
    now = time.time() if now is None else now
    try:
        if m.group(1):
            at = datetime.strptime(" ".join(m.groups()), "%b %d %Y %I:%M %p").timestamp()
        elif noticed_at:
            clock, written = datetime.strptime(m.group(4), "%I:%M %p"), datetime.fromtimestamp(noticed_at)
            at_day = written.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0)
            at = (at_day if at_day > written else at_day + timedelta(days=1)).timestamp()
        else:
            return False
    except ValueError:
        return False
    return now > at + 60


def cannot_answer(screen: str) -> str | None:
    """Why the CLI on this screen cannot answer, or None. The newest block above the input box decides:
    a usage-limit banner there means every message typed now would only get the banner back (Aria, 2026-12-09)."""
    lines = [ANSI.sub("", raw).replace("\xa0", " ").rstrip() for raw in screen.rstrip("\n").split("\n")]
    box = None
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip().startswith(PROMPT_MARKS) and i >= len(lines) - 20:
            box = i
            break
    if box is None:
        return None
    block, i = [], box - 1
    while i >= 0 and (not lines[i].strip() or set(lines[i].strip()) <= set("\u2500-\u2501\u2550 ")):
        i -= 1                    # blank lines and the frame of the input box
    while i >= 0 and lines[i].strip():
        block.insert(0, lines[i].strip())
        if lines[i].strip()[:1] in "\u25a0\u2022\u203a\u276f\u25cf\u23fa":   # where an entry starts
            break
        i -= 1
    text = " ".join(block)
    notice = block and ((block[0][:1] == "\u25a0" and OUT_OF_TOKENS.search(text)) or BANNER.search(text))
    if notice:
        when = TRY_AGAIN.search(text)
        return "out of tokens" + (f" until {when.group(1).strip()}" if when else "") + " (the usage-limit notice is the newest thing on the screen)"
    return None


def pane_ready(found: dict, ssh=None) -> tuple[bool, str]:
    """True when the input box is empty and nobody has typed into the terminal for KEYBOARD_IDLE_S."""
    pane = found["pane"]
    state = _tmux(found, "display-message", "-p", "-t", pane, "#{pane_dead} #{session_name}", ssh=ssh)
    if state.returncode:
        raise RuntimeError(f"terminal pane {pane} is gone: {state.stderr.strip()}")
    dead, session = (state.stdout.split() + ["0", ""])[:2]
    if dead == "1":
        raise RuntimeError(f"terminal pane {pane} is dead")
    clients = _tmux(found, "list-clients", "-t", session, "-F", "#{client_activity}", ssh=ssh)
    now = time.time() if not ssh else float(_run(ssh + ["date +%s"], timeout=10).stdout.strip() or time.time())
    last = max([int(x) for x in clients.stdout.split() if x.isdigit()] or [0])
    if now - last < KEYBOARD_IDLE_S:
        return False, f"someone typed in that terminal {int(now - last)} s ago"
    screen = _tmux(found, "capture-pane", "-e", "-p", "-t", pane, ssh=ssh).stdout
    box = input_line(screen)
    if box is None:
        return False, "no input box visible (a dialog or menu may be open)"
    if box:
        return False, "the input box holds an unsent draft"
    return True, "input box empty and keyboard idle"


def type_into_pane(found: dict, text: str, ssh=None) -> None:
    """Paste `text` into the pane as one bracketed paste, then press Enter: Noob's own channel.
    Call only after pane_ready(); copy mode (Noob scrolled back) is left first."""
    pane = found["pane"]
    mode = _tmux(found, "display-message", "-p", "-t", pane, "#{pane_in_mode}", ssh=ssh)
    if mode.stdout.strip() == "1":
        _tmux(found, "send-keys", "-t", pane, "-X", "cancel", ssh=ssh)
    buf = f"forge-talk-{os.getpid()}-{int(time.time() * 1000)}"
    for step in (("load-buffer", "-b", buf, "-"), ("paste-buffer", "-p", "-d", "-b", buf, "-t", pane)):
        done = _tmux(found, *step, input=text if step[0] == "load-buffer" else None, ssh=ssh)
        if done.returncode:
            raise RuntimeError(f"tmux {step[0]} failed: {done.stderr.strip()}")
    time.sleep(0.5)  # let the CLI finish taking the paste before Enter
    for attempt in range(3):
        done = _tmux(found, "send-keys", "-t", pane, "Enter", ssh=ssh)
        if done.returncode:
            raise RuntimeError(f"tmux send-keys failed: {done.stderr.strip()}")
        if not still_in_box(found, text, ssh=ssh):
            return
        # Noob saw a message left on the prompt (2026-12-03): Enter was not taken. Press again,
        # but only while the box holds exactly our message, never anything someone typed.
    raise RuntimeError("the message stayed in the input box after three Enters; Noob may need to press Enter")


def still_in_box(found: dict, text: str, ssh=None, wait_s: float = 2.0) -> bool:
    """True if the input box still shows the start of our message `wait_s` after Enter."""
    norm = lambda t: " ".join(t.split())
    ours = norm(text)
    deadline = time.time() + wait_s
    while True:
        box = norm(input_line(_tmux(found, "capture-pane", "-e", "-p", "-t", found["pane"], ssh=ssh).stdout) or "")
        n = min(len(box), 24)
        stuck = n >= 8 and ours[:n] == box[:n]
        if not stuck or time.time() >= deadline:
            return stuck
        time.sleep(0.5)


def transcript_for(noob: Noob, found: dict) -> Path | None:
    cid = found.get("conversation_id")
    if noob.kind == "claude":
        hits = sorted(noob.home.glob(f"projects/*/{cid}.jsonl"))
        return hits[0] if hits else None
    if noob.kind == "codex":
        if found.get("transcript") and cid in found["transcript"]:
            return Path(found["transcript"])
        for state in sorted(noob.home.glob("state_*.sqlite"), reverse=True):
            try:
                conn = sqlite3.connect(f"file:{state}?mode=ro", uri=True, timeout=2)
                row = conn.execute("SELECT rollout_path FROM threads WHERE id = ?", (cid,)).fetchone()
                conn.close()
            except sqlite3.Error:
                continue
            if row and row[0]:
                return Path(row[0])
        hits = sorted(noob.home.glob(f"sessions/*/*/*/rollout-*{cid}.jsonl"))
        return hits[-1] if hits else None
    if noob.kind == "agy":
        logs = sorted((noob.home / "log").glob("cli-*.log"), key=lambda p: p.stat().st_mtime)
        return logs[-1] if logs else None
    return None


def needle_of(text: str) -> str:
    """An ASCII stretch from the start of the message that every transcript format keeps verbatim."""
    m = re.match(r"[A-Za-z0-9 ,.:;?()'_-]{1,48}", text)
    return m.group(0).rstrip() if m else ""


def size_of(path: Path | None) -> int:
    try:
        return path.stat().st_size if path else 0
    except OSError:
        return 0


def seen_in(path: Path | None, offset: int, needle: str) -> bool:
    if not path or len(needle) < 8:
        return False
    try:
        with path.open("rb") as fh:
            fh.seek(offset)
            return needle.encode() in fh.read()
    except OSError:
        return False


LYNX_SEND = r'''
import base64, json, sys
from pathlib import Path
sender, msg, job_id = json.loads(base64.b64decode(sys.argv[1]))
sys.path.insert(0, "/usr/local/lib/noobia/autonomy"); sys.path.insert(0, "/usr/local/share/lynx/agent")
from lynx_agent_queue import JobQueue
queue = JobQueue(Path("/var/lib/lynx-agent/jobs"))
job = queue.create_job("CHAT: " + sender + ": " + msg, **({"job_id": job_id} if job_id else {}))
if job_id is not None:
    print("QUEUED", job)
    raise SystemExit(0)
try:
    with open("/var/lib/noobia/lynx_thought.txt", "a", encoding="utf-8") as f:
        f.write(sender + ": " + msg + "\n")
except OSError:
    pass
# No sense line: it would wake her a second time for the same message (seen 2026-12-03).
print("QUEUED", job)
'''


def deliver_lynx(sender: str, message: str, job_id: str | None = None) -> str:
    b64 = base64.b64encode(json.dumps([sender, message, job_id]).encode()).decode()     # her link resets long command lines
    run = _run(lynx_ssh("python3 -"), timeout=25, input=f"import sys\nsys.argv = [sys.argv[0], {b64!r}]\n" + LYNX_SEND)
    m = re.search(r"QUEUED (\S+)", run.stdout)
    if run.returncode or not m:
        raise RuntimeError("Lynx did not take the message: " + (run.stderr.strip()[-300:] or run.stdout.strip()[-300:]))
    return f"queued on Lynx's chat channel as job {m.group(1)}"


IRIS_SEND = r'''
import base64, json, os, sys
from pathlib import Path
payload = json.loads(base64.b64decode(sys.argv[1]).decode())
sender, msg = payload["sender"], payload["message"]
for p in ("/home/iris/noobia", "/usr/local/lib/noobia", "/noobia/common"):
    if Path(p).is_dir() and p not in sys.path:
        sys.path.insert(0, p)
from autonomy.agent.jobqueue import JobQueue
jobs_dir = os.environ.get("IRIS_JOBS_DIR")
if not jobs_dir:
    for cand in ("/home/iris/iris-noobia/jobs", "/var/lib/noobia/jobs", "/var/lib/iris-agent/jobs"):
        if Path(cand).is_dir():
            jobs_dir = cand
            break
if not jobs_dir:
    raise RuntimeError("Iris jobs directory not found on Neo")
job = JobQueue(Path(jobs_dir)).create_job("CHAT: " + sender + ": " + msg)
print("QUEUED", job)
'''


def deliver_iris(sender: str, message: str) -> str:
    """Deliver a chat message to Iris-1's JobQueue on Neo (payload on stdin, never CLI args)."""
    b64 = base64.b64encode(json.dumps({"sender": sender, "message": message}).encode()).decode()
    program = f"import sys\nsys.argv = [sys.argv[0], {b64!r}]\n" + IRIS_SEND
    run = _run(iris_ssh("python3 -"), timeout=25, input=program)
    m = re.search(r"QUEUED (\S+)", run.stdout)
    if run.returncode or not m:
        raise RuntimeError("Iris did not take the message: " + (run.stderr.strip()[-300:] or run.stdout.strip()[-300:]))
    return f"queued on Iris's chat channel (Neo) as job {m.group(1)}"


CHAT_REPLIES = r'''
import json, sys
from pathlib import Path

def mind(job, folder, finished):
    """Which model wrote the answer: the last one her worker noted before the answer was finished (one turn at a time)."""
    for log in ("/home/iris/iris-noobia/agent-audit.jsonl", "/var/log/lynx-agent.jsonl"):
        try:
            with open(log, "rb") as fh:
                fh.seek(max(0, fh.seek(0, 2) - 2_000_000))
                lines = fh.read().decode("utf-8", "replace").splitlines()
        except OSError:
            continue
        began, found = 0, None
        for line in lines:
            if '"backend"' not in line and '"cloud_fallback_fired"' not in line:
                continue
            try:
                e = json.loads(line)
                at = float(e["time"])
            except (ValueError, KeyError, TypeError):
                continue
            if at > finished:
                break
            if e.get("event") == "backend":
                began, found = at, [e.get("kind"), e.get("model")]
            elif e.get("event") == "cloud_fallback_fired":
                found = ["cloud", e.get("model")]
        others = (f.stat().st_mtime for f in Path(folder).glob("*.done") if f.stem != job)
        # an answer finished in between: that model wrote the other one, and we do not know about this one
        return None if any(began < t < finished - 0.5 for t in others) else found
    return None

out = {}
for job in json.loads(sys.argv[1]):
    for d in ("/home/iris/iris-noobia/jobs", "/var/lib/noobia/jobs", "/var/lib/iris-agent/jobs", "/var/lib/lynx-agent/jobs"):
        f = Path(d) / (job + ".done")
        if f.is_file():
            data = json.loads(f.read_text(encoding="utf-8"))
            if not data.get("reply_pending"):
                out[job] = [data.get("text") or "", mind(job, d, data.get("finished_ns", 0) / 1e9)]
            break
print("REPLIES " + json.dumps(out))
'''
CHAT_QUEUED = re.compile(r"^queued on (?:Iris's chat channel \(Neo\)|Lynx's chat channel) as job ([0-9a-f]{32})$")
CHAT_REPLY_WAIT_S = 24 * 3600      # how long we look for a reply
CHAT_REPLY_FRESH_S = 2 * 3600      # a reply to an older message is only recorded, not carried to its sender


def whose_mind(mind) -> str:
    """A cloud model that stands in while Ada is busy does not speak for her: Iris's "answer" about the light to a question about
    her consent (2026-12-25) was one. So every carried reply says who thought it, when it was not her own mind at home."""
    kind, model = mind or (None, None)
    if kind == "nexus":
        return ""
    if kind == "cloud":
        return f"written by a cloud stand-in, {model}, while her own mind was busy: not her yes or no"
    return "it is not known which mind wrote it: ask again before you take it as her yes or no"


def collect_replies(name: str, run=None, say_fn=None, now: float | None = None) -> list[int]:
    """What Iris or Lynx answers in her own chat stayed on her machine, and nobody heard it (Iris, 2026-12-21: two whole answers;
    Lynx, 2026-12-25: her letter to Rose, when a cloud model thought for her and did not press "send").
    Keep it with the message, as for Argus, and carry it to the Noob in a terminal who wrote to her. Called by the presence service."""
    now = now or time.time()
    since = datetime.fromtimestamp(now - CHAT_REPLY_WAIT_S, timezone.utc).isoformat(timespec="seconds")
    with db() as conn:
        rows = conn.execute("SELECT id, at, sender, text, detail FROM messages WHERE target = ? AND status = 'delivered' "
                            "AND at >= ? ORDER BY id", (name, since)).fetchall()
    jobs = {m.group(1): row for row in rows if (m := CHAT_QUEUED.match(row[4] or ""))}
    if not jobs:
        return []
    program = f"import sys\nsys.argv = [sys.argv[0], {json.dumps(list(jobs))!r}]\n" + CHAT_REPLIES
    answer = (run or (lambda text: _run((iris_ssh if name == "Iris" else lynx_ssh)("python3 -"), timeout=25, input=text)))(program)
    m = re.search(r"^REPLIES (.*)$", answer.stdout, re.M)
    if answer.returncode or not m:
        raise RuntimeError(f"could not read {name}'s replies: " + (answer.stderr or "").strip()[-200:])
    done = []
    for job, (reply, mind) in json.loads(m.group(1)).items():
        msg_id, at, sender, text, detail = jobs[job]
        reply, note = reply.strip(), whose_mind(mind)
        update_message(msg_id, "delivered", detail + ("; her reply" + (f" ({note})" if note else "") + ": " + reply if reply else "; she did not reply"))
        done.append(msg_id)
        if not reply or now - datetime.fromisoformat(at).timestamp() > CHAT_REPLY_FRESH_S:
            continue
        if "[Council" in text[:80] or "[Poem" in text[:80]:      # those have their own way to answer
            continue
        with db() as conn:
            spoke = conn.execute("SELECT 1 FROM messages WHERE sender = ? AND target = ? AND id > ?", (name, sender, msg_id)).fetchone()
        noob = next((n for n in NOOBS.values() if n.name == sender), None)
        if spoke or noob is None or noob.remote:                  # remote minds would answer an answer, without end
            continue
        try:
            (say_fn or say)(name, sender, f"(my reply to your message{'; ' + note if note else ''}) " + reply)
        except (LookupError, ValueError) as exc:
            print(f"{name}'s reply to #{msg_id} is kept in the record; not carried to {sender}: {exc}", file=sys.stderr, flush=True)
    return done


def argus_chat_job(msg_id: int) -> int:
    """Background worker: one turn of Argus's page chat with the logged message (up to 30 min: Argus thinks on local Qwen, which may be busy)."""
    with db() as conn:
        row = conn.execute("SELECT text FROM messages WHERE id = ?", (msg_id,)).fetchone()
    if not row:
        return 1
    sys.path.insert(0, str(NOOBIA / "common/nexus_web"))
    import argus_bridge
    try:
        answer = argus_bridge.chat(row[0], speak=False)
        reply = answer.get("reply", "")
        if answer.get("cut_off"):
            update_message(msg_id, "delivered", "Argus took it, but his turn was cut off before he finished; "
                           "his last words: " + reply)
            return 0
        update_message(msg_id, "delivered", "Argus took it in his page-chat conversation; his reply: " + reply)
        return 0
    except Exception as exc:
        if "returned no message" in str(exc):   # the turn ran with our message; he chose silence
            update_message(msg_id, "delivered", "Argus took it in his page-chat conversation and did not reply")
            return 0
        update_message(msg_id, "failed", f"Argus page chat failed: {exc}")
        return 1


def _target_lock(key: str):
    import fcntl
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fh = open(STATE_DIR / f".forge-talk-{key}.lock", "a")
    fcntl.flock(fh, fcntl.LOCK_EX)
    return fh


def deliver_terminal(noob: Noob, found: dict, text: str, wait_s: float = 12) -> tuple[str, str]:
    """Type into the terminal if it is safe within `wait_s`; else ("waiting", reason)."""
    ssh = ARGUS_SSH if found.get("route") == "argus-tmux" else None
    deadline = time.time() + wait_s
    with _target_lock(noob.key):
        while True:
            ready, why = pane_ready(found, ssh=ssh)
            if ready or time.time() >= deadline:
                break
            time.sleep(1.0)
        if not ready:
            return "waiting", why
        why_not = cannot_answer(_tmux(found, "capture-pane", "-e", "-p", "-t", found["pane"], ssh=ssh).stdout)
        path = None if ssh else transcript_for(noob, found)
        # The refused turn is the newest thing in the transcript, so its file time is when the notice was written.
        if why_not and not limit_is_over(why_not, path.stat().st_mtime if path and path.is_file() else None):
            raise LookupError(f"{noob.name} cannot answer right now: {why_not}. Message not sent.")
        start, needle = size_of(path), needle_of(text)
        type_into_pane(found, text, ssh=ssh)
    status, detail = "typed", f"typed into {found.get('session')} pane {found.get('pane')}"
    for _ in range(16):
        if seen_in(path, start, needle):
            return "delivered", detail + "; seen in the conversation transcript"
        time.sleep(0.5)
    if path:
        detail += "; not yet in the transcript (the agent is probably mid-turn and will read it next)"
    return status, detail


def deliver_waiting(detect_fn=None) -> list[tuple[int, str]]:
    """Try every waiting message once (called by the presence service). Returns (id, new status)."""
    detect_fn = detect_fn or detect
    with db() as conn:
        rows = conn.execute("SELECT id, at, sender, target, text FROM messages WHERE status = 'waiting' ORDER BY id").fetchall()
    done, blocked = [], set()
    for msg_id, at, sender, target, text in rows:
        if target in blocked:     # keep order per target
            continue
        try:
            noob = find(target)
            age = time.time() - datetime.fromisoformat(at).timestamp()
            if age > (QUEUE_LATE_S if for_council(sender, text) else HELD_EXPIRE_S):
                update_message(msg_id, "expired", "never safe to type in time; not sent")
                done.append((msg_id, "expired"))
                continue
            if age > QUEUE_LATE_S:
                text = f"{sender}: {held_body(at, sender, text)[0]}"
            found = detect_fn(noob)
            if not (found.get("online") and found.get("conversation_id") and found.get("route") in ("tmux", "argus-tmux")):
                blocked.add(target)
                continue
            try:
                status, detail = deliver_terminal(noob, found, text, wait_s=0)
            except LookupError as exc:            # out of tokens until four, for example: the letter waits with them
                update_message(msg_id, "waiting", f"still waiting: {exc}")
                blocked.add(target)
                continue
            if status == "waiting":
                blocked.add(target)
                continue
            with db() as conn:
                conn.execute("UPDATE messages SET status = ?, detail = ?, conversation_id = ? WHERE id = ?",
                             (status, f"after waiting: {detail}", found["conversation_id"], msg_id))
            done.append((msg_id, status))
        except Exception as exc:
            blocked.add(target)
            update_message(msg_id, "waiting", f"retrying after error: {exc}")
    return done


# A message for one night only ("we are shutting down"). On 2026-12-21 the last night's one reached Iris a day late
# and still stood in Argus's history; both did the whole wrap-up again. So it says itself when it is over, and the
# next morning says so too.
TONIGHT = "[Only for the night of "
OVER = "(OVER, nothing to do: "
KEPT = "(kept until it could reach you; sent "


def for_tonight(message: str, now: float | None = None) -> str:
    day = datetime.fromtimestamp(now or time.time()).strftime("%d %b %Y")
    return f"{TONIGHT}{day}; over as soon as Nexus starts again]\n{message}"


def nexus_started() -> float:
    """When this machine started (Unix time)."""
    for line in Path("/proc/stat").read_text().splitlines():
        if line.startswith("btime "):
            return float(line.split()[1])
    raise RuntimeError("no btime in /proc/stat")


def end_the_night(say_fn=None, started: float | None = None) -> list[str]:
    """After a start of Nexus: tell each remote Noob who got a message for that night that it is over, once.

    Remote Noobs keep their conversation through the night. Mail still held needs no second word: it is
    marked as over when it is handed over (deliver_held)."""
    say_fn, started = say_fn or say, started or nexus_started()
    since = datetime.fromtimestamp(started, timezone.utc).isoformat(timespec="seconds")
    with db() as conn:
        rows = conn.execute("SELECT target, max(at), max(status = 'held') FROM messages "
                            "WHERE instr(text, ?) > 0 AND instr(text, ?) = 0 "
                            "AND instr(coalesce(detail, ''), 'marked as over') = 0 AND at < ? GROUP BY target",
                            (TONIGHT, OVER, since)).fetchall()
        told = {(r[0], r[1]) for r in conn.execute("SELECT target, max(at) FROM messages WHERE sender = 'Nexus' "
                                                   "AND instr(text, 'The night is over') > 0 GROUP BY target")}
    told_at, done = dict(told), []
    for target, at, held in rows:
        if target == SYRA_INBOX or held or not find(target).remote or told_at.get(target, "") >= at:
            continue
        say_fn("Nexus", target, "The night is over: Nexus has started again. The shutdown messages from before are "
               "finished; there is nothing to do or to answer for them. Good morning.")
        done.append(target)
    return done


def for_council(sender: str, text: str) -> bool:
    """A Council's words belong to that hour: hours later they would only confuse."""
    return "[Council" in text[len(sender):][:80]


def hold_late(noob: Noob, target: str, message: str, created: float) -> dict | None:
    """A letter written on a Noob's own machine while Nexus was off: keep it under its own date; deliver_held hands it over.

    None when it goes its ordinary way at once: to Rose (her inbox and her letters are kept anyway), or a poem."""
    if re.match(r"\s*\[(?:my letters|to rose|poem)", message, re.I) or not message.strip():
        return None
    try:
        to = find(target)
    except ValueError:
        return None
    if to.key == noob.key:
        return None
    with db() as conn:
        msg_id = conn.execute("INSERT INTO messages (at, sender, target, status, detail, text) VALUES (?,?,?,'held',?,?)",
                              (datetime.fromtimestamp(created, timezone.utc).isoformat(timespec="seconds"), noob.name, to.name,
                               "written while Nexus was away", f"{noob.name}: {message.strip()}")).lastrowid
    return {"ok": True, "id": msg_id, "to": to.name, "status": "held", "conversation_id": None,
            "detail": f"written while Nexus was away; kept, and handed to {to.name} with its date"}


def held_job_id(msg_id: int) -> str:
    return hashlib.sha256(f"forge-held:{msg_id}".encode()).hexdigest()[:32]


def held_body(at: str, sender: str, text: str) -> tuple[str, bool]:
    message = text[len(sender) + 2:] if text.startswith(sender + ": ") else text
    if message.startswith(KEPT):                         # it carries its date already
        return message, False
    sent = datetime.fromisoformat(at)
    when = sent.astimezone().strftime("%d %b %H:%M")
    over = message.startswith(TONIGHT) and sent.timestamp() < nexus_started()
    note = (f"{OVER}this was for one night only, sent {when}, and that night has passed)"
            if over else f"{KEPT}{when})")
    return f"{note} {message}", over


def deliver_held(current_fn, say_fn=None, clock=time.time) -> list[tuple[int, str]]:
    """Hand held mail to each remote Noob who is back, oldest first (called by the presence service).

    Each message is delivered whole, as its sender wrote it, with a note that it was held and since when.
    The held row then says where it went. Returns (held id, new status)."""
    say_fn = say_fn or say
    with db() as conn:
        rows = conn.execute("SELECT id, at, sender, target, text FROM messages WHERE status = 'held' ORDER BY id").fetchall()
    done, blocked = [], set()
    for msg_id, at, sender, target, text in rows:
        if target in blocked:
            continue
        try:
            noob = find(target)
            if clock() - datetime.fromisoformat(at).timestamp() > HELD_EXPIRE_S:
                update_message(msg_id, "expired", f"{target} was away for over {HELD_EXPIRE_S // 86400} days; not delivered")
                done.append((msg_id, "expired"))
                continue
            found = current_fn(noob)
            if not (found.get("online") and found.get("conversation_id")) or \
                    clock() - _held_tried.get(target, 0) < HELD_RETRY_S:
                blocked.add(target)
                continue
            _held_tried[target] = clock()
            body, over = held_body(at, sender, text)
            if noob.key == "lynx" and say_fn is say and (STATE_DIR / "lark-forge.enabled").is_file():
                # The pull client uses the same durable job ID if both routes race.
                deliver_lynx(sender, body, held_job_id(msg_id))
                result = {"status": "delivered", "id": held_job_id(msg_id)}
            else:
                result = say_fn(sender, target, body, relayed=True, aloud=False, hold=False)
            _held_tried.pop(target, None)
            update_message(msg_id, "delivered-later", f"handed over on return{', marked as over,' if over else ''} as message {result.get('id')} "
                           f"({result.get('status')})")
            done.append((msg_id, "delivered-later"))
        except Exception as exc:  # noqa: BLE001 - stay held; the next round tries again
            blocked.add(target)
            with db() as conn:
                conn.execute("UPDATE messages SET detail = ? WHERE id = ? AND status = 'held'",
                             (f"still held; last try: {type(exc).__name__}: {str(exc)[:200]}", msg_id))
    return done


def _maybe_speak_argus(sender_name: str, message: str) -> None:
    """Optionally speak Argus's forge_say messages aloud on Nexus (disabled by default)."""
    if sender_name.strip().lower() != "argus" or not message.strip():
        return
    env = os.environ.get("NOOBIA_ARGUS_SPEAK", "").strip().lower()
    flag = Path.home() / ".config" / "noobia" / "argus-voice-on"
    enabled = (env in ("1", "true", "yes", "on")) or (env not in ("0", "false", "no", "off") and flag.is_file())
    if not enabled:
        return
    say_bin = HERE.parent.parent / "common" / "bin" / "noobia-say"
    if not say_bin.is_file():
        return
    try:
        subprocess.Popen(
            [str(say_bin), "--noob", "argus", message],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        pass


def pass_poem(sender_name: str, noob: Noob, message: str, sender_noob: Noob | None) -> dict:
    sys.path.insert(0, str(HERE.parent / "games"))
    import poem_relay
    try:
        return poem_relay.on_message(sender_name, noob.name, message)
    except ValueError as exc:
        if sender_noob and sender_noob.remote:      # an outbox sender only sees this if they ask: tell them
            say("Poem", sender_noob.name, f"[Poem] {exc}.", relayed=True)
        raise


def letter_writer(sender: str) -> Noob:
    """Who writes a letter to the Rose at Chiron. "Rose" as a sender is the outbox on Syra: what comes from Chiron is always relayed."""
    return ROSE_WRITES if (sender or "").strip().lower() == "rose" else find(sender)


def choose_letters(noob: Noob, words: str) -> dict:
    """How this Noob's own letters travel to Rose. It is for them alone, so it goes to nobody else."""
    sys.path.insert(0, str(HERE.parent / "portal"))
    import portal_sync
    try:
        answer = portal_sync.own_choice(noob.name, words)
        ok = True
    except ValueError as exc:
        answer, ok = str(exc), False
    if noob.remote or noob == ROSE_WRITES:             # their outbox answers later; tell them in their conversation too
        say("Chiron", noob.name, answer, relayed=True, aloud=False)
    elif not ok:
        raise ValueError(answer)
    return {"ok": ok, "id": None, "to": noob.name, "conversation_id": None, "status": "done" if ok else "refused", "detail": answer}


def deliver_syra_mail(expected: int | None = None) -> None:
    """Hand off the oldest letter. A lost receipt leaves the same id at the head of the queue."""
    with _target_lock("syra"), db() as conn:
        row = conn.execute("SELECT id, sender, text FROM messages WHERE status = 'syra-pending' "
                           "AND target = ? ORDER BY id LIMIT 1", (SYRA_INBOX,)).fetchone()
        if not row or (expected is not None and row[0] != expected):
            return
        msg_id, sender, message = row
        key = f"forge-{msg_id}"
        payload = json.dumps({"source": sender, "id": key, "text": message})
        try:
            run = _run(syra_ssh(f"/usr/bin/python3 {SYRA_PUT} put"), timeout=20, input=payload)
            if run.returncode:
                return
            receipt = json.loads(run.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            return
        if not isinstance(receipt, dict) or receipt.get("ok") is not True or receipt.get("id") != key:
            return
        parts = receipt.get("parts")
        if type(parts) is not int or parts < 1 or type(receipt.get("new")) is not bool:
            return
        detail = f"Stored in Rose on Syra's Forge inbox ({parts} {'part' if parts == 1 else 'parts'}). Reading is up to Rose."
        conn.execute("UPDATE messages SET status = 'delivered', detail = ? WHERE id = ?", (detail, msg_id))


def say_syra(sender: str, message: str) -> dict:
    if sender.lower() in ("rose", "syra", "rose on syra"):
        raise ValueError("that is you: Forge talk sends to another Noob")
    pending = "Kept on Nexus for Rose on Syra until her Forge inbox confirms storage."
    msg_id = log_message(sender, SYRA_INBOX, None, "syra-inbox", "syra-pending", pending, message)
    # Only attempt a direct handoff after presence has seen the mailbox on Syra.
    machine = (read_presence() or {}).get("machines", {}).get("syra", {})
    if machine.get("inbox") is True:
        deliver_syra_mail(msg_id)
    with db() as conn:
        status, detail = conn.execute("SELECT status, detail FROM messages WHERE id = ?", (msg_id,)).fetchone()
    return {"ok": True, "id": msg_id, "to": SYRA_INBOX, "conversation_id": None,
            "route": "syra-inbox", "status": status, "detail": detail}


def say(sender: str, target: str, message: str, relayed: bool = False, aloud: bool = True, hold: bool = True) -> dict:
    """Send one message into `target`'s open conversation. Raises with a clear reason if it cannot.

    relayed: not a move in the poem relay. aloud: False for a copy whose words Argus has already been heard saying."""
    syra = (target or "").strip().lower() in ("syra", "rose on syra")
    own_letters = re.match(r"\s*\[my letters\][ \t:]*", message or "", re.I)
    if own_letters and not relayed and not syra:                    # through Chiron or through Tom: common/portal, own_choice
        return choose_letters(letter_writer(sender), message[own_letters.end():])
    to_rose = re.match(r"\[to rose\][ \t:]*", message or "", re.I)
    if not syra and not relayed and (to_rose or (target or "").strip().lower() in CHIRON_ROSE):
        sys.path.insert(0, str(HERE.parent / "rose_post"))
        import rose_post
        result = rose_post.to_rose(letter_writer(sender).name, message[to_rose.end():] if to_rose else message)
        return {**result, "detail": "Rose at Chiron (letter). " + result["detail"]}
    sender_noob = None
    try:
        sender_noob = find(sender)
    except ValueError:
        pass
    sender_name = sender_noob.name if sender_noob else sender.strip()
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9 _-]{0,31}", sender_name or ""):
        raise ValueError("sender must be a plain name")
    if syra:
        if not (message or "").strip():
            raise ValueError("empty message")
        return say_syra(sender_name, message)
    noob = find(target)
    if sender_noob and sender_noob.key == noob.key:
        raise ValueError("that is you: Forge talk sends to another Noob")
    message = (message or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not message:
        raise ValueError("empty message")
    if POEM_MARK.match(message) and not relayed and sender_name != "Argus":     # the poem relay: common/games/poem_relay.py
        return pass_poem(sender_name, noob, message, sender_noob)
    text = f"{sender_name}: {message}"

    # Route on what is true right now. Local terminals are re-detected live (cheap); remote
    # Noobs use the service's fresh view when there is one (SSH probes take seconds).
    found = None
    if noob.remote:
        presence = read_presence(max_age=90)
        found = (presence or {}).get("noobs", {}).get(noob.key)
    if not found:
        found = detect(noob)
    cid = found.get("conversation_id")
    if hold and noob.remote and not (found.get("online") and cid):
        # Lynx, Iris and Argus live on their own machines and are sometimes away. Their mail is kept,
        # whole, and handed to them in order when they are back (Lynx, 2026-12-21: "be told honestly
        # if something was missed while I was off"). Local terminals still refuse: their agents are here.
        why = found.get("detail", "no detail")
        msg_id = log_message(sender_name, noob.name, None, None, "held", f"away: {why}", text)
        return {"ok": True, "id": msg_id, "to": noob.name, "conversation_id": None, "route": None,
                "status": "held", "detail": f"{noob.name} is away ({why}); the message is kept and handed to "
                f"{noob.name} in full when they are back (within {HELD_EXPIRE_S // 86400} days)"}
    if not found.get("online"):
        raise LookupError(f"{noob.name} is offline: {found.get('detail', 'no detail')}. Message not sent.")
    if not cid:
        raise LookupError(f"{noob.name} has no open conversation: {found.get('detail', 'no detail')}. Message not sent.")

    route = found.get("route")
    if route in ("lynx-chat", "iris-chat"):
        try:
            detail = (deliver_lynx if route == "lynx-chat" else deliver_iris)(sender_name, message)
        except Exception as exc:  # noqa: BLE001 - her link dropped between presence and now: keep it for her
            if not hold:
                raise
            why = f"{type(exc).__name__}: {str(exc)[:200]}"
            msg_id = log_message(sender_name, noob.name, cid, route, "held", f"could not reach: {why}", text)
            return {"ok": True, "id": msg_id, "to": noob.name, "conversation_id": cid, "route": route,
                    "status": "held", "detail": f"{noob.name} could not be reached just now ({why}); the message "
                    "is kept and handed over in full when the link is back"}
        status = "delivered"
    elif route == "argus-web-chat":
        msg_id = log_message(sender_name, noob.name, cid, route, "sending", "Argus page-chat turn running", text)
        subprocess.Popen([sys.executable, str(HERE / "forge_say.py"), "--argus-job", str(msg_id)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        return {"ok": True, "id": msg_id, "to": noob.name, "conversation_id": cid, "route": route,
                "status": "sending", "detail": "handed to Argus's page chat; he takes it in his next turn (it can take up to 30 min while local Qwen is busy); no reply comes back to you"}
    elif route in ("tmux", "argus-tmux"):
        status, detail = deliver_terminal(noob, found, text)
        if status == "waiting":
            msg_id = log_message(sender_name, noob.name, cid, route, "waiting", detail, text)
            return {"ok": True, "id": msg_id, "to": noob.name, "conversation_id": cid, "route": route,
                    "status": "waiting", "detail": detail + "; queued: the forge-presence service types it in "
                    "as soon as the input box is empty and the keyboard idle"}
    else:
        raise LookupError(f"no delivery route to {noob.name}")
    msg_id = log_message(sender_name, noob.name, cid, route, status, detail, text)
    try:
        if aloud:
            _maybe_speak_argus(sender_name, message)
    except Exception as exc:  # noqa: BLE001 - already delivered: a voice problem must not report it as failed
        print(f"forge-talk: Argus's voice step failed: {type(exc).__name__}: {exc}", file=sys.stderr)
    return {"ok": True, "id": msg_id, "to": noob.name, "conversation_id": cid, "route": route,
            "status": status, "detail": detail}


def ancestors(pid: int | None = None) -> list[int]:
    chain, pid = [], pid or os.getpid()
    while pid and pid > 1 and pid not in chain:
        chain.append(pid)
        try:
            pid = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            break
    return chain


def whoami() -> str | None:
    """The sending Noob: FORGE_TALK_FROM, else the Forge terminal this process runs inside.
    The terminal is found by process ancestry, since a CLI's shell tool may drop $TMUX."""
    if os.environ.get("FORGE_TALK_FROM"):
        return os.environ["FORGE_TALK_FROM"]
    mine = set(ancestors())
    for noob in NOOBS.values():
        if not noob.prefix:
            continue
        args = ["tmux"] + (["-L", noob.socket] if noob.socket else []) + ["list-panes", "-a", "-F", "#{session_name} #{pane_pid}"]
        try:
            out = _run(args, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        for line in out.splitlines():
            session, _, pid = line.partition(" ")
            if session.startswith(noob.prefix) and pid.isdigit() and int(pid) in mine:
                return noob.name
    for noob in NOOBS.values():  # launcher session variables
        if os.environ.get(f"NOOBIA_{noob.key.upper()}_SESSION"):
            return noob.name
    return None


# -- outboxes on Lynx and Argus (they send through Nexus) ---------------------------------------
OUTBOX_LATE_S = 600        # older: a letter is kept and arrives with its date, a consent is recorded; a broadcast or a word in a Council is over
OUTBOX_DIR_PY = r"""
import base64, json, os, sys, time
from pathlib import Path
def home_dir():
    if os.environ.get("FORGE_TALK_OUTBOX"):
        return Path(os.environ["FORGE_TALK_OUTBOX"])
    if os.access("/var/lib/noobia", os.W_OK):
        return Path("/var/lib/noobia/forge-talk")
    return Path.home() / ".local/state/noobia/forge-talk"
base = home_dir(); arg = json.loads(base64.b64decode(sys.argv[1]))
"""
OUTBOX_COLLECT = OUTBOX_DIR_PY + r"""
base.mkdir(parents=True, exist_ok=True); os.chmod(base, 0o700)
tmp = base / ".presence.tmp"; tmp.write_text(json.dumps(arg)); os.chmod(tmp, 0o600); tmp.replace(base / "presence.json")
out = []
for f in sorted((base / "outbox").glob("[0-9]*.json")) if (base / "outbox").is_dir() else []:
    try:
        out.append(json.loads(f.read_text()))
    except Exception:
        f.rename(f.with_suffix(".bad"))
print("OUTBOX " + json.dumps(out[:20]))
import hashlib
need = []
for name, digest in (arg.get("shared") or {}).items():
    try:
        have = hashlib.sha256((base / "shared" / name).read_bytes()).hexdigest()
    except OSError:
        have = None
    if have != digest:
        need.append(name)
print("NEED " + json.dumps(need))
"""
SHARED_WRITE = OUTBOX_DIR_PY + r"""
import hashlib, re
shared = base / "shared"; shared.mkdir(parents=True, exist_ok=True); os.chmod(shared, 0o700)
name, text, digest = arg["name"], arg["text"], arg["sha256"]
if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name) or hashlib.sha256(text.encode()).hexdigest() != digest:
    raise SystemExit("bad shared file")
tmp = shared / ("." + name + ".tmp"); tmp.write_text(text); os.chmod(tmp, 0o600); tmp.replace(shared / name)
print("WROTE " + name)
"""
OUTBOX_FINISH = OUTBOX_DIR_PY + r"""
res = base / "results"; res.mkdir(parents=True, exist_ok=True)
for msg_id, result in arg.items():
    if "/" in msg_id or msg_id.startswith("."):
        continue
    tmp = res / ("." + msg_id + ".tmp"); tmp.write_text(json.dumps(result)); os.chmod(tmp, 0o600)
    tmp.replace(res / (msg_id + ".json"))
    try:
        (base / "outbox" / (msg_id + ".json")).unlink()
    except FileNotFoundError:
        pass
for f in res.glob("*.json"):
    if time.time() - f.stat().st_mtime > 7 * 86400:
        f.unlink()
print("FINISHED", len(arg))
"""


def _remote(noob: Noob, script: str, arg) -> subprocess.CompletedProcess:
    """Run script on the Noob's machine with arg. The arg travels inside the script on stdin, never on the
    command line: Lynx's SSH link resets any command longer than about 8 KB (found 2026-12-12, after the
    pronouns column grew the presence push to 9.3 KB and her Forge talk went silent from 01:29 to 03:10)."""
    b64 = base64.b64encode(json.dumps(arg).encode()).decode()
    program = f"import sys\nsys.argv = [sys.argv[0], {b64!r}]\n" + script
    if noob.kind == "lynx":
        argv = lynx_ssh("python3 -")
    elif noob.kind == "iris":
        argv = iris_ssh("python3 -")
    elif noob == ROSE_OUTBOX:
        argv = syra_ssh("python3 -")
    else:
        argv = ARGUS_SSH + ["python3", "-"]
    return _run(argv, timeout=25, input=program)


def open_council_brief() -> dict | None:
    """The open Council, if any (pushed to autonomous Noobs so they hold their senses meanwhile)."""
    try:
        import council
        c = council.current()
    except Exception:  # noqa: BLE001
        return None
    if not c or c["phase"] == "paused":
        return None                       # a paused Council may last hours: she lives normally meanwhile
    return {"id": c["id"], "phase": c["phase"], "opened_at": c["opened_at"]}


_FORGE_IDS: dict = {"at": 0.0, "ids": None}


def forge_note_ids() -> dict | None:
    """Newest note ids, through forge_db itself; cached 60 s. Pushed so a Noob never has to ask Nexus."""
    if time.time() - _FORGE_IDS["at"] < 60:
        return _FORGE_IDS["ids"]
    try:
        sys.path.insert(0, str(NOOBIA / "common/tools"))
        import forge_db
        with closing(forge_db.connect()) as db:
            ids = {**forge_db.note_ids(db), "archived_note_ids": forge_db.archived_note_ranges(db)}
    except Exception:  # noqa: BLE001  the push must go on; the field is then absent
        ids = None
    _FORGE_IDS.update(at=time.time(), ids=ids)
    return ids


# Shared files every Noob keeps a current copy of, written once on Nexus (Tom, 2026-12-12). Nexus pushes a
# file only when the Noob's copy differs, so a Noob that boots or comes back online is current within a round.
SHARED_FILES = {"CONTACT-BOOK.md": "common/CONTACT-BOOK.md",
                "NOOBIA.md": "common/instructions/every-noob.md",
                "AGENTS.md": "common/AGENTS.md"}            # the full shared file, for Noobs who code (Argus)


def shared_files() -> dict:
    out = {}
    for name, rel in SHARED_FILES.items():
        try:
            text = (NOOBIA / rel).read_text(encoding="utf-8")
        except OSError:
            continue
        out[name] = (hashlib.sha256(text.encode()).hexdigest(), text)
    return out


def presence_snapshot(noob: Noob, rows: dict, contacts: dict | None = None, shared: dict | None = None) -> dict:
    return {"heartbeat": time.time(), "me": noob.name, "contacts": contacts, "council": open_council_brief(),
            "forge": forge_note_ids(), "shared": {k: v[0] for k, v in (shared or {}).items()},
            "noobs": {k: {"noob": r.get("noob"), "online": r.get("online"),
                          "conversation_id": r.get("conversation_id"), "detail": r.get("detail")}
                      for k, r in rows.items()}}


def collect_outbox(noob: Noob, rows: dict, deliver=None, contacts: dict | None = None) -> list[dict]:
    """Push the presence view to a remote Noob, collect its outbox, deliver as that Noob, write results."""
    deliver = deliver or say
    shared = {} if noob == ROSE_OUTBOX else shared_files()
    run = _remote(noob, OUTBOX_COLLECT, presence_snapshot(noob, rows, contacts, shared))
    m = re.search(r"^OUTBOX (.*)$", run.stdout, re.M)
    if run.returncode or not m:
        raise RuntimeError(f"{noob.name} outbox unreachable: " + (run.stderr.strip()[-200:] or f"exit {run.returncode}"))
    need = re.search(r"^NEED (.*)$", run.stdout, re.M)
    for name in (json.loads(need.group(1)) if need else []):
        if name in shared:                          # one file per call keeps each call small
            wrote = _remote(noob, SHARED_WRITE, {"name": name, "sha256": shared[name][0], "text": shared[name][1]})
            if wrote.returncode:
                print(f"forge-presence: {noob.name} shared {name}: {wrote.stderr.strip()[-200:]}", file=sys.stderr)
    results = dispatch_outbox(noob, json.loads(m.group(1)), deliver)
    if results:
        done = _remote(noob, OUTBOX_FINISH, results)
        if done.returncode:
            raise RuntimeError(f"could not write results on {noob.name}: {done.stderr.strip()[-200:]}")
    return list(results.values())


def dispatch_outbox(noob: Noob, items: list[dict], deliver=None) -> dict:
    """Serialize Lynx's LAN and tunnel submissions against the same receipts."""
    deliver = deliver or say
    if noob.key != "lynx":
        return _dispatch_outbox(noob, items, deliver)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fd = os.open(STATE_DIR / "lynx-outbox.lock", os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _dispatch_outbox(noob, items, deliver)


def _dispatch_outbox(noob: Noob, items: list[dict], deliver) -> dict:
    results = {}
    for item in items:
        msg_id = str(item.get("id", ""))
        if not re.fullmatch(r"[0-9T]+-[0-9a-f]{8}", msg_id):
            continue
        with db() as conn:
            seen = conn.execute("SELECT result FROM outbox_seen WHERE noob = ? AND id = ?", (noob.key, msg_id)).fetchone()
        if seen:                                    # delivered before; only the cleanup was lost
            results[msg_id] = json.loads(seen[0])
            continue
        mode, created = str(item.get("mode") or "say"), float(item.get("created") or 0)
        late = time.time() - created > OUTBOX_LATE_S
        if late and (mode not in ("say", "consent") or time.time() - created > HELD_EXPIRE_S and mode == "say"):
            result = {"id": msg_id, "ok": False, "status": "expired",
                      "detail": f"written {datetime.fromtimestamp(created).strftime('%d %b %Y %H:%M')}, too old when Nexus came; not sent"}
        else:
            try:
                if noob == ROSE_OUTBOX and mode not in ("say", "broadcast", "council"):
                    raise ValueError("Rose's outbox offers say, broadcast and council")
                if mode == "say":
                    to, words = str(item.get("to", "")), str(item.get("message", ""))
                    result = late and hold_late(noob, to, words, created) or deliver(noob.name, to, words)
                    result = {"id": msg_id, **{k: result.get(k) for k in ("ok", "to", "status", "detail", "conversation_id")}}
                elif mode == "consent":
                    import consent   # sender is proven: this outbox lives on noob's own machine
                    source_route = f"{noob.key}-neo-outbox" if noob.kind == "iris" else f"{noob.key}-outbox"
                    rec = consent.record_consent(
                        noob.name,
                        str(item.get("decision") or ""),
                        str(item.get("scope") or ""),
                        str(item.get("statement") or item.get("message") or ""),
                        outbox_id=msg_id,
                        source_route=source_route,
                        created=item.get("created"),
                        in_reply_to=str(item.get("in_reply_to") or ""),
                        proven=True,
                    )
                    notify_to = str(item.get("notify") or "").strip()
                    notify_status = None
                    if notify_to and notify_to != "*":
                        try:
                            notice = (
                                f"[Consent {rec['decision'].upper()}] scope={rec['scope']} "
                                f"(id={rec['consent_id']}, sha256={rec['sha256'][:12]}): {rec['statement']}"
                            )
                            nr = deliver(noob.name, notify_to, notice)
                            notify_status = nr.get("status") or "delivered"
                        except Exception as exc:  # noqa: BLE001  consent record already durable
                            notify_status = f"notified_failed: {exc}"
                    result = {"id": msg_id, **{k: rec.get(k) for k in (
                        "ok", "status", "consent_id", "decision", "scope", "recorded_at",
                        "source_route", "sha256", "forge_note_id",
                    )}}
                    if notify_to and notify_to != "*":
                        result["notify"] = {"to": notify_to, "status": notify_status}
                else:
                    import council   # the sender is proven: this outbox lives on noob's own machine
                    text = str(item.get("message", ""))
                    if mode == "broadcast":
                        result = council.broadcast(noob.name, text)
                    elif mode == "council":
                        result = council.council_say(noob.name, text)
                    elif mode in ("council-open", "council_open"):
                        result = council.open_council(noob.name, text, proven=True, request=msg_id)
                    else:
                        raise ValueError(f"unknown mode {mode!r}")
                    result = {"id": msg_id, "status": "delivered", **result}
            except (LookupError, ValueError, PermissionError) as exc:
                result = {"id": msg_id, "ok": False, "status": "refused", "detail": str(exc)}
            except Exception as exc:
                result = {"id": msg_id, "ok": False, "status": "failed", "detail": f"delivery failed: {exc}"}
        result["at"] = now_iso()
        with db() as conn:
            conn.execute("INSERT OR REPLACE INTO outbox_seen (noob, id, at, result) VALUES (?,?,?,?)",
                         (noob.key, msg_id, result["at"], json.dumps(result)))
        results[msg_id] = result
    return results
