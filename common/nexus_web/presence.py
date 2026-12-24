"""Who is online and what runs: the Nexus hub's live directory.

- Noobs: every inhabitant in Noobia's one contact book (common/CONTACT-BOOK.md,
  read with common/tools/contact_book.py), checked by the route that fits
  them. Those whose address is Nexus by their live tmux sessions and
  processes; those with an IP of their own by a TCP probe of their probe
  ports (ping when no port answers). Anyone with no address on record says so
  instead of guessing.
- Services: every systemd unit (system and user) whose command runs from
  /noobia, with its state and the TCP ports its main process listens on.

Read-only and bounded: probes time out after 0.6 s, commands after 5 s.
A background sampler refreshes everything every 30 s.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(NOOBIA / "common/tools"))
import contact_book  # noqa: E402
INTERVAL_S = 30.0
PROBE_TIMEOUT_S = 0.6

# Local agents on Nexus: tmux socket (None = default) and session prefix.
LOCAL_SESSIONS = {
    "aria": (None, "noobia-aria-"),
    "banshee": (None, "noobia-banshee-"),
    "gwyn app nub": (None, "noobia-gwyn-"),
    "dushich": ("dushich-clean", "noobia-dushich-solo-"),
}


def _run(args: list[str], timeout: float = 5.0) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


# -- probes ------------------------------------------------------------------------------------
def tcp_open(ip: str, port: int, timeout: float = PROBE_TIMEOUT_S) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def pings(ip: str) -> bool:
    return bool(_run(["ping", "-c", "1", "-W", "1", ip], timeout=3).count(" 0% packet loss"))


def probe_host(entry: dict) -> dict:
    ip, ports = entry.get("ip"), [int(p) for p in entry.get("ports") or []]
    if not ip:
        return {"state": "unknown", "detail": "no address on record"}
    # SSH ports only when nothing else answers: a bare TCP open on SSH is logged by the Noob
    # as a pre-auth visit, and Lynx's security sense counts those as probes.
    first = [p for p in ports if p not in (22, 2222)] or ports
    with ThreadPoolExecutor(max_workers=max(1, len(ports))) as pool:
        open_ports = [p for p, ok in zip(first, pool.map(lambda p: tcp_open(ip, p), first)) if ok]
        rest = [p for p in ports if p not in first]
        if not open_ports and rest:
            open_ports = [p for p, ok in zip(rest, pool.map(lambda p: tcp_open(ip, p), rest)) if ok]
    if open_ports:
        return {"state": "online", "detail": f"{ip} · ports {', '.join(map(str, open_ports))} answer",
                "ip": ip, "open": open_ports, "probed": ports}
    if pings(ip):
        return {"state": "reachable", "detail": f"{ip} answers ping; no service port open",
                "ip": ip, "open": [], "probed": ports}
    return {"state": "offline", "detail": f"{ip} does not answer", "ip": ip, "open": [], "probed": ports}


def tmux_sessions(socket_name: str | None) -> list[str]:
    args = ["tmux"] + (["-L", socket_name] if socket_name else []) + ["list-sessions", "-F", "#{session_name}"]
    return [s for s in _run(args, timeout=3).split() if s]


def local_state(name: str, procs_text: str) -> dict | None:
    """Presence of a Noob who lives on Nexus, or None when they do not."""
    key = name.lower()
    if key in LOCAL_SESSIONS:
        sock, prefix = LOCAL_SESSIONS[key]
        sessions = [s for s in tmux_sessions(sock) if s.startswith(prefix)]
        if sessions:
            return {"state": "online", "where": "Nexus",
                    "detail": f"session {sessions[-1]}" + (f" (+{len(sessions) - 1})" if len(sessions) > 1 else "")}
        if key == "dushich" and "11434" in _run(["ss", "-tlnH", "( sport = :11434 )"], timeout=3):
            return {"state": "online", "where": "Nexus", "detail": "helper ready on Ollama; no Solo session"}
        return {"state": "offline", "where": "Nexus", "detail": "no live session"}
    if key == "aigel":
        live = "aigel_intake.py" in procs_text or "nexus_web.py" in procs_text
        return {"state": "online" if live else "offline", "where": "Nexus",
                "detail": "intake and page on :112" if live else "intake not running"}
    return None


def forge_state(name: str, path: Path | None = None) -> dict | None:
    """Read a Forge conversation status for Iris or the separate Syra machine check."""
    path = path or Path.home() / ".local/state/noobia/forge-presence.json"
    try:
        data = json.loads(path.read_text())
        if name == "Syra":
            machine = data.get("machines", {}).get("syra", {})
            if not 0 <= time.time() - machine.get("checked_at", 0) < 120 or not machine.get("online"):
                return None
            return {"state": "reachable", "where": name, "detail": "Syra answered over pinned SSH"}
        row = (data.get("noobs") or {}).get(name.lower())
    except (OSError, ValueError, AttributeError, TypeError):
        return None
    if not row:
        return None
    return {"state": "online" if row.get("online") else "offline", "where": row.get("host") or "own board",
            "detail": "awake, seen by Forge talk" if row.get("online") else "not reachable by Forge talk"}


def noobs() -> list[dict]:
    procs_text = _run(["ps", "-eo", "args"], timeout=3)
    entries, remote = [], []
    for person in contact_book.read()["inhabitants"]:
        entry = {"name": person["name"], "who": person["who"]}
        if person["name"].lower() == "noob":
            entry.update(state="human", where="—", detail="the human co-founder: presence not tracked")
        elif person["machine"]:
            state = forge_state("Syra") if person["machine"] == "Syra" else local_state(person["name"], procs_text)
            entry.update(state
                         or {"state": "unknown", "where": person["machine"],
                             "detail": f"lives on {person['machine']}; no presence check yet"})
            entry["where"] = person["machine"]
        elif person["ip"]:
            entry.update(where="network")
            remote.append((entry, person))
        else:
            entry.update(forge_state(person["name"])
                         or {"state": "unknown", "where": "—", "detail": "no network address on record yet"})
        entries.append(entry)
    with ThreadPoolExecutor(max_workers=max(1, len(remote))) as pool:
        for (entry, _), result in zip(remote, pool.map(lambda pair: probe_host(pair[1]), remote)):
            entry.update(result)
    return entries


# -- services ---------------------------------------------------------------------------------
def parse_show(text: str) -> list[dict]:
    """Blocks of `systemctl show -p ...` output (blank-line separated) as dicts."""
    units, current = [], {}
    for line in text.splitlines() + [""]:
        if not line.strip():
            if current:
                units.append(current)
            current = {}
            continue
        key, _, value = line.partition("=")
        current[key] = value
    return units


def listening_ports() -> dict[int, list[int]]:
    """pid -> TCP ports it listens on (only processes `ss` may see)."""
    found: dict[int, list[int]] = {}
    for line in _run(["ss", "-tlnpH"], timeout=3).splitlines():
        fields = line.split()
        if len(fields) < 4:
            continue
        port = fields[3].rsplit(":", 1)[-1]
        for pid in re.findall(r"pid=(\d+)", line):
            if port.isdigit() and int(port) not in found.setdefault(int(pid), []):
                found[int(pid)].append(int(port))
    return found


def services() -> list[dict]:
    ports = listening_ports()
    found = []
    for scope in ([], ["--user"]):
        names = [l.split()[0] for l in _run(["systemctl", *scope, "list-units", "--type=service", "--all",
                                             "--no-legend", "--plain"]).splitlines() if l.split()]
        if not names:
            continue
        text = _run(["systemctl", *scope, "show", "-p",
                     "Id,Description,ActiveState,SubState,MainPID,ExecStart,ActiveEnterTimestamp", *names])
        for unit in parse_show(text):
            if str(NOOBIA) not in unit.get("ExecStart", ""):
                continue
            pid = int(unit.get("MainPID") or 0)
            port_list = sorted(ports.get(pid, []))
            match = re.search(r"\(port (\d+)\)", unit.get("Description", ""))
            if not port_list and match:  # a capability service hides its sockets from ss
                port_list = [int(match.group(1))]
            found.append({"unit": unit.get("Id", "?"), "scope": "user" if scope else "system",
                          "description": unit.get("Description", ""),
                          "active": unit.get("ActiveState", "?"), "sub": unit.get("SubState", "?"),
                          "since": unit.get("ActiveEnterTimestamp", ""), "ports": port_list})
    order = {"active": 0, "activating": 1, "failed": 2, "inactive": 3}
    return sorted(found, key=lambda u: (order.get(u["active"], 4), u["unit"]))


# -- sampler ---------------------------------------------------------------------------------
class PresenceSampler:
    def __init__(self, interval: float = INTERVAL_S):
        self.interval = interval
        self.lock = threading.Lock()
        self.snapshot: dict = {"ready": False}
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="presence-sampler", daemon=True)

    def start(self) -> "PresenceSampler":
        self.thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def sample(self) -> dict:
        started = time.time()
        people, units = noobs(), services()
        snapshot = {"ready": True, "time": time.time(), "took_s": round(time.time() - started, 2),
                    "interval_s": self.interval, "noobs": people, "services": units}
        with self.lock:
            self.snapshot = snapshot
        return snapshot

    def current(self) -> dict:
        with self.lock:
            return self.snapshot

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.sample()
            except Exception as exc:  # noqa: BLE001 - keep sampling
                with self.lock:
                    self.snapshot = {**self.snapshot, "error": f"{type(exc).__name__}: {exc}"}
            self._stop.wait(self.interval)
