"""The Noobia wall: data for the status screen on Argus's monitor (/wall).

One sampler thread per kind of data, all read-only and bounded:

- machines: `common/vitals/vitals.py` on every machine with a route (Nexus locally, Argus's
  Pi over `ssh argus`, Lynx over her pinned link), every 5 s (Lynx 10 s, 60 s while she
  saves power). Each machine keeps a 10-minute history for the scrolling graphs.
- screens: what each Noob's conversation looks like right now. Forge agents: their tmux pane
  as it appears in the Forge window (any CLI). Lynx: the tail of her spoken thoughts. Argus:
  his web chat turns. Iris: whether she is awake; her own replies only while IRIS_WORDS_YES
  exists (her recorded consent; remove the file to stop at once).
  Every mirrored conversation is first cleaned of Iris's words (until her yes) and of Rose's letters
  (`Private`): the others read them in their own terminals, the room does not.
- talk: the latest Forge talk messages and the Council of Noobia's state.
- memories: Argus's authored, wall-visible memories from his historian DB (every 5 min).
- git: recent commits on main and, per file, its full text at that commit (on demand).

The screens are private enough that the HTTPS gateway serves /api/v1/wall only to the
machines in WALL_CLIENTS (Argus's Pi and Nexus).
"""

from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
VITALS = NOOBIA / "common/vitals/vitals.py"
STATE = Path(os.environ.get("HOME", "/home/aria")) / ".local/state/noobia"
IRIS_WORDS_YES = Path(os.environ.get("HOME", "/home/aria")) / ".config/noobia/wall-iris-words"
ROSE_WALL_STYLE = Path(os.environ.get("HOME", "/home/aria")) / ".config/noobia/wall-rose-style.json"
IRIS_WORDS_EVERY = 60
ROSE_STATUS_EVERY = 30
HISTORY_POINTS = 120
SCREEN_LINES = 220
for _p in (NOOBIA / "common/forge_talk", NOOBIA / "lynx/tools", NOOBIA / "common/autonomy"):
    if str(_p) not in sys.path:
        sys.path.append(str(_p))

CONTROL = ["-o", "ControlMaster=auto", "-o", f"ControlPath={STATE}/wall-ssh-%C", "-o", "ControlPersist=120"]
ARGUS_SSH = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=5", *CONTROL, "argus"]

PAGE = Path(__file__).resolve().parent / "pages/wall.html"


def iris_vitals() -> list[str]:
    import forge_talk
    argv = forge_talk.iris_ssh("python3 -")        # her NanoPi, through her own tunnel, with the key Forge talk uses
    argv[1:1] = CONTROL
    return argv


def syra_vitals() -> list[str]:
    import forge_talk
    argv = forge_talk.syra_ssh("python3 -")        # Syra, pinned SSH + hostname=syra, read-only vitals
    argv[1:1] = CONTROL
    return argv


def syra_inbox_status() -> dict | None:
    """Read-only inbox_status (busy, open, autonomy_paused) from rose-chat.sock; never reads conversation text."""
    import forge_talk
    cmd = (
        "python3 -c 'import json, socket; s = socket.socket(socket.AF_UNIX); s.settimeout(3); "
        "s.connect(\"/run/user/1000/rose-chat.sock\"); s.sendall(b\"{\\\"type\\\": \\\"inbox_status\\\"}\\n\"); "
        "print(s.makefile().readline().strip())'"
    )
    argv = forge_talk.syra_ssh(cmd)
    argv[1:1] = CONTROL
    run = _run(argv, timeout=8)
    if run.returncode or not run.stdout.strip():
        return None
    data = json.loads(run.stdout.strip())
    return {
        "busy": bool(data.get("busy")),
        "open": int(data.get("open") or 0),
        "autonomy_paused": bool(data.get("autonomy_paused")),
    }


def lynx_ssh(command: str) -> list[str]:
    from lynx_wifi_v19_contact import ssh_command
    argv = ssh_command("192.168.100.107", command)
    argv[-2:-2] = ["-p", "2222", *CONTROL]
    return argv


# Machines with a route for vitals. Others in the contact book appear with reachability only.
MACHINES = [
    {"name": "Nexus", "who": "Aria, Banshee, Dushich, Gwyn, Aigel", "argv": None, "every": 5},
    {"name": "Argus Pi", "who": "Argus", "argv": lambda: ARGUS_SSH + ["python3", "-"], "every": 5},
    {"name": "Lynx", "who": "Lynx", "argv": lambda: lynx_ssh("python3 -"), "every": 10, "saving_every": 60},
    {"name": "Iris", "who": "Iris", "argv": iris_vitals, "every": 30},     # a small board
    {"name": "Syra", "who": "Rose", "argv": syra_vitals, "every": 30},     # Rose's Pi 5
]
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07")


def _run(argv, timeout=15, input=None) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout, input=input)


def memory_excerpts(rows: list[dict]) -> list[dict]:
    """Keep authored prose on the wall; citations remain in the historian DB."""
    items = []
    for row in rows:
        if not row.get("wall_visible"):
            continue
        body = row.get("body") or ""
        if body.startswith("# "):
            body = body.partition("\n")[2]
        body = re.split(r"(?m)^## Evidence\b", body, maxsplit=1)[0]
        for paragraph in re.split(r"\n\s*\n", body):
            paragraph = re.sub(r"\s+", " ", paragraph).strip()
            if not paragraph or paragraph.startswith("#") or re.fullmatch(r"\d{4}-\d{2}-\d{2}", paragraph):
                continue
            while paragraph:
                part = paragraph[:600]
                if len(paragraph) > 600 and " " in part:
                    part = part.rsplit(" ", 1)[0]
                items.append({"date": row["date"], "title": row["title"], "text": part})
                paragraph = paragraph[len(part):].strip()
    return items[:80]


RUN = 5                  # this many words in a row from a private text mark a line as private
HIDDEN = "(private)"


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


class Private:
    """Takes out of a mirrored conversation what is not for the room: what Iris said or was told (her "not now",
    2026-12-18; off while IRIS_WORDS_YES exists) and the letters to and from Rose. If the records cannot be read,
    nothing is shown."""

    def __init__(self):
        self.key, self.runs, self.text = None, set(), ""

    def _texts(self) -> list[str]:
        texts = []
        if not IRIS_WORDS_YES.exists():
            with closing(sqlite3.connect(f"file:{STATE / 'forge-talk.db'}?mode=ro", uri=True, timeout=2)) as db:
                rows = db.execute("SELECT sender, text, (SELECT count(DISTINCT target) FROM messages b WHERE b.text=a.text) "
                                  "FROM messages a WHERE 'Iris' IN (sender, target) ORDER BY id DESC LIMIT 400").fetchall()
            # a broadcast to everybody is not hers, and of a poem only her own lines are (below)
            texts += [text for sender, text, to in rows if "[Poem" not in text[:40] and (sender == "Iris" or to == 1)]
            if (STATE / "poem-relay.db").exists():
                with closing(sqlite3.connect(f"file:{STATE / 'poem-relay.db'}?mode=ro", uri=True, timeout=2)) as db:
                    for lines, rule in db.execute("SELECT lines, rule FROM turns WHERE noob='Iris'"):
                        texts += [lines or "", rule or ""]
        if (STATE / "rose-letters.db").exists():
            with closing(sqlite3.connect(f"file:{STATE / 'rose-letters.db'}?mode=ro", uri=True, timeout=2)) as db:
                texts += ["\n".join(line for line in body.split("\n") if not line.startswith("    "))     # indented: a quotation
                          for (body,) in db.execute("SELECT body FROM letters")]
        return texts

    def refresh(self) -> None:
        files = [STATE / name for name in ("forge-talk.db", "forge-talk.db-wal", "poem-relay.db", "rose-letters.db")] + [IRIS_WORDS_YES]
        key = [(f.stat().st_mtime_ns, f.stat().st_size) if f.exists() else None for f in files]
        if key == self.key:
            return
        runs, joined = set(), []
        for text in self._texts():
            words = _words(text)
            runs.update(tuple(words[i:i + RUN]) for i in range(len(words) - RUN + 1))
            joined.append(" ".join(words))
        self.runs, self.text, self.key = runs, " | ".join(f" {t} " for t in joined), key

    def clean(self, text: str | None) -> str | None:
        if not text:
            return text
        try:
            self.refresh()
        except (OSError, sqlite3.Error):
            return HIDDEN
        lines = text.split("\n")
        words = [_words(line) for line in lines]
        hide = [any(tuple(w[i:i + RUN]) in self.runs for i in range(len(w) - RUN + 1)) for w in words]
        inside = False
        for n, line in enumerate(lines):           # her message may be on a screen before it is in the records
            said = re.match(r"\W*Iris: ", line) and not IRIS_WORDS_YES.exists()
            inside = bool(said) or (inside and bool(line.strip()) and not re.match(r"\s*[●⎿❯›•✻✢─╭╰]", line))
            hide[n] = hide[n] or inside
        # a short rest of a wrapped or broken sentence, next to a hidden line
        for order in (range(len(lines)), range(len(lines) - 1, -1, -1)):
            near = False
            for n in order:
                if not words[n]:
                    continue
                if not hide[n] and near and len(words[n]) < RUN and f" {' '.join(words[n])} " in self.text:
                    hide[n] = True
                near = hide[n]
        out = []
        for line, gone in zip(lines, hide):
            if not gone:
                out.append(line)
            elif not out or out[-1] != HIDDEN:
                out.append(HIDDEN)
        return "\n".join(out)


def iris_screen(row: dict, items: list[dict] | None) -> dict:
    """Iris's conversation window: awake or not, and (only with her yes) what she herself said."""
    if not row:
        state = "Iris: no status yet."
    elif row.get("online"):
        state = "Iris is awake."
    else:
        try:
            since = datetime.fromisoformat(row["since"]).astimezone().strftime(" since %H:%M on %d %B")
        except (KeyError, TypeError, ValueError):
            since = ""
        state = f"Iris is not reachable{since}."
    lines = []
    for item in items or []:
        text = str(item.get("text") or item.get("reply") or "").strip()
        if text:
            when = time.strftime("%H:%M", time.localtime(item.get("ts") or 0))
            lines.append(f"[{when}] Iris: {text}")      # her side only, never what others wrote to her
    return {"noob": "Iris", "kind": "words" if lines else "status", "text": "\n".join(lines + [state]),
            "updated": time.time()}


def rose_style(path: Path | None = None) -> dict:
    """Optional wall colour/emblem Rose can choose for herself later (no words in her name)."""
    style = {"color": "#fb7185", "emblem": "🌹"}
    try:
        raw = json.loads((path or ROSE_WALL_STYLE).read_text())
        if isinstance(raw.get("color"), str) and re.fullmatch(r"#[0-9a-fA-F]{6}", raw["color"]):
            style["color"] = raw["color"]
        if isinstance(raw.get("emblem"), str) and 1 <= len(raw["emblem"].strip()) <= 4:
            style["emblem"] = raw["emblem"].strip()
    except (OSError, ValueError, AttributeError):
        pass
    return style


def rose_screen(machine: dict | None, wake: dict | None, inbox: dict | None,
                now: float | None = None, style: dict | None = None) -> dict:
    """Rose's wall tile: honest machine and service states only. Never conversation, journal, or letters."""
    now = time.time() if now is None else now
    st = style or rose_style()
    m = machine or {}
    fresh = bool(m.get("online")) and 0 <= now - (m.get("checked_at") or 0) < 120
    up = fresh or inbox is not None
    w = wake or {}
    resting = bool(w.get("resting"))
    paused = bool((inbox or {}).get("autonomy_paused")) or bool(w.get("paused"))
    busy = bool((inbox or {}).get("busy"))
    queued = int((inbox or {}).get("open") or 0)
    if not up:
        summary = "Syra is off (not reachable)."
        step = "offline"
    elif busy:
        summary = "Syra is up · Rose is awake and in a conversation" + (" (autonomy paused)." if paused else ".")
        step = "talking"
    elif resting:
        summary = "Syra is up · autonomy resting by Rose's own wish."
        step = "paused"
    elif paused:
        summary = "Syra is up · autonomy paused (human conversation open)."
        step = "paused"
    else:
        summary = f"Syra is up · Rose is awake ({queued} waiting)." if queued else "Syra is up · Rose is awake."
        step = "awake"
    lines = [f"{st['emblem']} Rose on Syra — {summary}"]
    if up:
        parts = [f"state: {step}"]
        if w.get("phase"):
            parts.append(f"boot check: {w['phase']}")
        if inbox is not None:
            parts.append(f"chat: {'busy' if busy else 'idle'}, {queued} waiting")
        lines.append(" · ".join(parts))
        problems = [str(p) for p in (w.get("problems") or []) if p]
        if problems:
            lines.append("attention: " + "; ".join(problems))
    lines.append("(states only — conversation, journal and letters stay private)")
    return {"noob": "Rose", "kind": "status", "state": step, "color": st["color"],
            "text": "\n".join(lines), "updated": now}


# The cloud fallback's daily caps, as on the hub page (hub.html, refreshTokens): requests, or tokens. None: no cap.
CLOUD_CAPS = (("groq", "Groq", "requests", 95), ("openrouter", "OpenRouter", "requests", 950),
              ("openai", "OpenAI", "tokens", 2_400_000), ("deepseek", "DeepSeek", None, None))
CLOUD_S = 10
_cloud: tuple[float, dict] = (0.0, {})


def cloud_rows(usage: dict) -> dict:
    """Today's (UTC) use of the shared cloud fallback, one row per provider in the order it is tried."""
    by = usage.get("by_provider") or {}
    rows = []
    for key, name, unit, cap in CLOUD_CAPS:
        u = by.get(key) or {}
        tokens, calls = int(u.get("tokens") or 0), int(u.get("calls") or 0)
        used = calls if unit == "requests" else tokens
        rows.append({"name": name, "tokens": tokens, "calls": calls, "cap": cap, "unit": unit,
                     "used_pct": min(100, round(100 * used / cap)) if cap else None})
    return {"available": True, "date": usage.get("date"), "rows": rows,
            "noobs": [{"name": k.capitalize(), "tokens": int(v.get("tokens") or 0)}
                      for k, v in sorted((usage.get("by_noob") or {}).items())]}


def cloud_usage() -> dict:
    """The shared token counter (Nexus:5057), asked at most every CLOUD_S seconds, also when it is down."""
    global _cloud
    if time.time() - _cloud[0] < CLOUD_S:
        return _cloud[1]
    url = os.environ.get("NOOBIA_TOKEN_COUNTER_URL", "http://127.0.0.1:5057")
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/v1/usage", timeout=1.5) as resp:
            got = cloud_rows(json.load(resp))
    except Exception as exc:  # noqa: BLE001  (the wall goes on without it, and says so)
        got = {"available": False, "error": type(exc).__name__}
    _cloud = (time.time(), got)
    return got


class Wall:
    def __init__(self, people=None, host=None, ollama=None, ups=None):
        self.people, self.host, self.ollama, self.ups = people, host, ollama, ups
        self.lock = threading.Lock()
        self.machines: dict[str, dict] = {}
        self.history: dict[str, dict] = {m["name"]: {k: deque(maxlen=HISTORY_POINTS)
                                                    for k in ("t", "cpu", "mem", "temp", "net", "bat")}
                                         for m in MACHINES}
        self.screens: dict[str, dict] = {}
        self.memories: dict = {"items": []}
        self._git: tuple[float, dict] = (0.0, {})
        self._stop = threading.Event()
        self._threads = [threading.Thread(target=f, name=f"wall-{f.__name__}", daemon=True)
                         for f in (self._machines_loop, self._screens_loop, self._remote_screens_loop, self._memories_loop)]

    def start(self) -> "Wall":
        STATE.mkdir(parents=True, exist_ok=True)
        for t in self._threads:
            t.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    # -- machines --------------------------------------------------------------------------------
    def sample_machine(self, m: dict) -> dict:
        if m["argv"] is None:
            run = _run([sys.executable, str(VITALS)], timeout=10)
        else:
            run = _run(m["argv"](), timeout=20, input=VITALS.read_text())
        if run.returncode:
            raise RuntimeError((run.stderr or run.stdout).strip()[-200:] or f"exit {run.returncode}")
        return json.loads(run.stdout)

    def _record(self, name: str, v: dict) -> None:
        h = self.history[name]
        temps = list((v.get("temps") or {}).values())
        net = sum(x["rx_kbps"] + x["tx_kbps"] for x in (v.get("net") or {}).values())
        h["t"].append(int(v["time"]))
        h["cpu"].append(v.get("cpu_pct"))
        h["mem"].append((v.get("memory") or {}).get("used_pct"))
        h["temp"].append(max(temps) if temps else None)
        h["net"].append(round(net, 1))
        h["bat"].append((v.get("battery") or {}).get("capacity"))

    def _machines_loop(self) -> None:
        due = {m["name"]: 0.0 for m in MACHINES}
        with ThreadPoolExecutor(max_workers=len(MACHINES)) as pool:
            while not self._stop.is_set():
                now = time.time()
                todo = [m for m in MACHINES if due[m["name"]] <= now]
                futures = {m["name"]: pool.submit(self.sample_machine, m) for m in todo}
                for m in todo:
                    name = m["name"]
                    try:
                        v = futures[name].result(timeout=30)
                        with self.lock:
                            self.machines[name] = {"name": name, "who": m["who"], "online": True, "vitals": v,
                                                   "checked": time.time()}
                            self._record(name, v)
                        saving = str(v.get("power_mode", "")).startswith("saving")
                        due[name] = time.time() + (m.get("saving_every", m["every"]) if saving else m["every"])
                    except Exception as exc:  # an offline machine stays on the wall, marked offline
                        with self.lock:
                            old = self.machines.get(name, {})
                            self.machines[name] = {**old, "name": name, "who": m["who"], "online": False,
                                                   "error": f"{type(exc).__name__}: {exc}"[:200], "checked": time.time()}
                        due[name] = time.time() + 30
                self._stop.wait(1.0)

    # -- screens ---------------------------------------------------------------------------------
    def _presence_doc(self) -> dict:
        try:
            return json.loads((STATE / "forge-presence.json").read_text())
        except (OSError, ValueError):
            return {}

    def _presence(self) -> dict:
        return self._presence_doc().get("noobs") or {}

    def _wakecheck_rose(self) -> dict:
        try:
            return json.loads((STATE / "wakecheck.json").read_text()).get("rose") or {}
        except (OSError, ValueError):
            return {}

    def capture_pane(self, row: dict) -> str | None:
        if not row.get("pane") or row.get("route") != "tmux" or row.get("host") not in (None, "Nexus"):
            return None
        argv = ["tmux"] + (["-L", row["socket"]] if row.get("socket") else []) + \
            ["capture-pane", "-p", "-J", "-S", f"-{SCREEN_LINES}", "-t", row["pane"]]
        run = _run(argv, timeout=5)
        if run.returncode:
            return None
        lines = ANSI.sub("", run.stdout).rstrip().splitlines()
        return "\n".join(lines[-SCREEN_LINES:])

    def _screens_loop(self) -> None:
        private = Private()
        while not self._stop.is_set():
            rows = self._presence()
            for key in ("aria", "banshee", "dushich", "gwyn"):
                row = rows.get(key) or {}
                try:
                    text = private.clean(self.capture_pane(row))
                except Exception:  # noqa: BLE001
                    text = None
                with self.lock:
                    self.screens[key] = {"noob": row.get("noob", key.title()), "kind": "terminal",
                                         "cli": row.get("cli"), "conversation": row.get("conversation_id"),
                                         "text": text, "updated": time.time() if text is not None else None}
            self._stop.wait(2.0)

    def _remote_screens_loop(self) -> None:
        private = Private()
        import argus_bridge
        import iris_bridge
        iris_items, iris_due = [], 0.0
        rose_inbox, rose_due = None, 0.0
        while not self._stop.is_set():
            try:
                run = _run(lynx_ssh("tail -n 120 /var/lib/noobia/lynx_thought.txt"), timeout=20)
                if run.returncode == 0:
                    with self.lock:
                        self.screens["lynx"] = {"noob": "Lynx", "kind": "thoughts", "text": private.clean(run.stdout.rstrip()),
                                                "updated": time.time()}
            except Exception:  # noqa: BLE001
                pass
            try:
                items = argus_bridge.history(0).get("items") or []
                lines = []
                for it in items[-40:]:
                    when = time.strftime("%H:%M", time.localtime(it.get("at", 0)))
                    text = it.get("text", "")
                    lines.append(f"[{when}] {text if ':' in text[:20] else 'Noob: ' + text}")
                    if it.get("reply"):
                        lines.append(f"        Argus: {it['reply']}")
                with self.lock:
                    self.screens["argus"] = {"noob": "Argus", "kind": "chat", "text": private.clean("\n".join(lines)),
                                             "updated": time.time()}
            except Exception:  # noqa: BLE001
                pass
            try:
                row = self._presence().get("iris") or {}
                if not IRIS_WORDS_YES.exists():
                    iris_items, iris_due = [], 0.0
                elif row.get("online") and time.time() >= iris_due:
                    iris_due = time.time() + IRIS_WORDS_EVERY
                    iris_items = iris_bridge.history().get("items") or []
            except Exception:  # noqa: BLE001
                pass
            with self.lock:
                self.screens["iris"] = iris_screen(row, iris_items)
            try:
                pdoc = self._presence_doc()
                syra = (pdoc.get("machines") or {}).get("syra") or {}
                wake = self._wakecheck_rose()
                if syra.get("online") and time.time() >= rose_due:
                    rose_due = time.time() + ROSE_STATUS_EVERY
                    rose_inbox = syra_inbox_status()
                elif not syra.get("online"):
                    rose_inbox, rose_due = None, 0.0
            except Exception:  # noqa: BLE001
                syra, wake, rose_inbox = {}, {}, None
            with self.lock:
                self.screens["rose"] = rose_screen(syra, wake, rose_inbox)
            self._stop.wait(10.0)

    # -- memories --------------------------------------------------------------------------------
    def _memories_loop(self) -> None:
        while not self._stop.is_set():
            try:
                run = _run([sys.executable, str(NOOBIA / "argus/tools/argus_client.py"), "memories"], timeout=40)
                if run.returncode:
                    raise ValueError("Argus memory request failed")
                rows = json.loads(run.stdout)
                items = memory_excerpts(rows)
                with self.lock:
                    self.memories = {"items": items}
            except Exception:  # noqa: BLE001
                pass
            self._stop.wait(300.0)

    # -- talk, council -----------------------------------------------------------------------------
    @staticmethod
    def talk() -> dict:
        out = {"messages": [], "council": None}
        try:
            conn = sqlite3.connect(f"file:{STATE / 'forge-talk.db'}?mode=ro", uri=True, timeout=2)
            rows = conn.execute("SELECT id, at, sender, target, status, substr(text, 1, 600) FROM messages "
                                "ORDER BY id DESC LIMIT 60").fetchall()
            if not IRIS_WORDS_YES.exists():             # her talk, both ways (answers quote her), stays off until she says yes
                rows = [r for r in rows if "Iris" not in (r[2], r[3]) and "[Poem" not in (r[5] or "")[:40]]   # poems carry her lines
            rows = [r for r in rows if r[2] != "Rose"][:30]       # her letters are for those she wrote to
            out["messages"] = [{"id": r[0], "at": r[1], "from": r[2], "to": r[3], "status": r[4], "text": r[5]}
                               for r in reversed(rows)]
            c = conn.execute("SELECT id, opened_at, agenda, phase FROM councils ORDER BY id DESC LIMIT 1").fetchone()
            if c:
                out["council"] = {"id": c[0], "opened_at": c[1], "agenda": c[2][:300], "phase": c[3]}
            conn.close()
        except sqlite3.Error:
            pass
        return out

    # -- git -------------------------------------------------------------------------------------
    def git(self) -> dict:
        at, cached = self._git
        if time.time() - at < 60 and cached:
            return cached
        run = _run(["git", "-C", str(NOOBIA), "log", "main", "-n", "30", "--since=4 days ago",
                    "--format=\x1e%h\x1f%an\x1f%at\x1f%s", "--name-status", "--no-renames"], timeout=15)
        commits = []
        for block in run.stdout.split("\x1e")[1:]:
            head, _, rest = block.partition("\n")
            h, author, at_s, subject = (head.split("\x1f") + ["", "", "0", ""])[:4]
            files = []
            for line in rest.splitlines():
                parts = line.split("\t")
                if len(parts) == 2 and parts[0] in ("A", "M"):
                    files.append({"status": parts[0], "path": parts[1]})
            commits.append({"hash": h, "author": author, "time": int(at_s or 0), "subject": subject, "files": files})
        result = {"commits": commits}
        self._git = (time.time(), result)
        return result

    def git_file(self, rev: str, path: str) -> dict:
        if not re.fullmatch(r"[0-9a-f]{7,40}", rev or ""):
            raise ValueError("invalid commit")
        commit = next((c for c in self.git()["commits"] if c["hash"].startswith(rev[:7])), None)
        if not commit or path not in [f["path"] for f in commit["files"]]:
            raise ValueError("that file is not in a recent commit")
        run = subprocess.run(["git", "-C", str(NOOBIA), "show", f"{rev}:{path}"], capture_output=True, timeout=10)
        data = run.stdout[:300_000]
        if run.returncode or b"\x00" in data[:8000]:
            return {"rev": rev, "path": path, "binary": True, "text": ""}
        return {"rev": rev, "path": path, "binary": False, "truncated": len(run.stdout) > len(data),
                "text": data.decode("utf-8", "replace")}

    # -- one bundle for the page ------------------------------------------------------------------
    def current(self) -> dict:
        with self.lock:
            machines = [dict(self.machines.get(m["name"], {"name": m["name"], "who": m["who"], "online": None}),
                             history={k: list(v) for k, v in self.history[m["name"]].items()})
                        for m in MACHINES]
            screens = dict(self.screens)
            memories = dict(self.memories)
        people = self.people.current() if self.people else {}
        gpu = {}
        if self.ollama:
            o = self.ollama.current()
            gpu = {k: o.get(k) for k in ("gpu", "line", "agents", "history") if k in o}
            gpu["loaded"] = [m.get("name") for m in (o.get("ollama") or {}).get("loaded", [])]
        tokens = []
        try:
            sys.path.insert(0, str(NOOBIA / "common/quota"))
            import quota
            for key in ("aria", "banshee", "gwyn"):
                q = quota.cached(key)
                if q:
                    tokens.append({"agent": q.get("agent"), "windows": q.get("windows", []),
                                   "family": q.get("model_family"), "checked": q.get("checked"), "error": q.get("error")})
        except Exception:  # noqa: BLE001
            pass
        host = self.host.current() if self.host else {}
        ups = self.ups.current() if self.ups else None
        return {"time": time.time(), "page": int(PAGE.stat().st_mtime), "machines": machines, "screens": screens, "memories": memories, "tokens": tokens, "cloud": cloud_usage(),
                "people": {"noobs": people.get("noobs") or [],
                           "services": [{k: u.get(k) for k in ("unit", "sub", "description")}
                                        for u in people.get("services") or []]},
                "gpu": gpu, "ups": ups, "work": host.get("work"), **self.talk()}
