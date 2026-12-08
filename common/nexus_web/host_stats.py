"""Nexus health for the hub: vitals, open ports, boots and resets, recent work.

Fast (every 5 s, with 10 minutes of history): CPU use and load, RAM and swap,
CPU / APU / NVMe temperatures, LAN traffic in and out, NVMe reads and writes.

Slow (cached): disks (60 s); every listening TCP port with its process, systemd
unit, and whether the LAN can reach it (60 s); recent work from Git and
forge-db (60 s); boots in the last week, marking ends with no clean shutdown as
unexpected resets, with the last power and temperature readings the reset
monitor (aria/nexus-reset-monitor.py) logged before each one (10 min).

Read-only: /proc, /sys, `journalctl`, `git log`, `forge-db changes`.
Sockets of other users' or capability-raised processes are not visible to us;
those ports show the socket's user and, for well-known ports, the usual owner.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import threading
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
RESET_LOG = NOOBIA / "aria/logs/nexus-reset-monitor.jsonl"
BACKUP_STATE = NOOBIA / "common/private/nexus-backup-state.json"
BACKUP_LATE_H, BACKUP_OLD_H = 30, 72   # it copies once a day; nexus-backup itself fails after 3 days
INTERVAL_S = 5.0
HISTORY_POINTS = 120          # 10 minutes at 5 s
WELL_KNOWN = {22: "sshd (SSH)", 53: "systemd-resolved (DNS)", 631: "cupsd (printing)",
              11434: "ollama (Ollama API)"}
_BOOT_ID = re.compile(rb'"boot_id"\s*:\s*"([0-9a-f-]{32,36})"')
REAL_FS = ("ext4", "ext3", "xfs", "btrfs", "vfat", "f2fs", "zfs")


def _run(args: list[str], timeout: float = 5.0) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as stream:
            return stream.read()
    except OSError:
        return ""


# -- fast vitals --------------------------------------------------------------------------
def cpu_times(text: str) -> tuple[int, int]:
    """(busy, total) jiffies from the first line of /proc/stat."""
    fields = [int(v) for v in text.split("\n", 1)[0].split()[1:]]
    idle = fields[3] + (fields[4] if len(fields) > 4 else 0)
    return sum(fields) - idle, sum(fields)


def meminfo(text: str) -> dict:
    values = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        if rest.strip():
            values[key] = int(rest.split()[0])  # kB
    total, avail = values.get("MemTotal", 0), values.get("MemAvailable", 0)
    swap_total, swap_free = values.get("SwapTotal", 0), values.get("SwapFree", 0)
    return {"mem_used_gib": round((total - avail) / 2**20, 1), "mem_total_gib": round(total / 2**20, 1),
            "swap_used_gib": round((swap_total - swap_free) / 2**20, 1), "swap_total_gib": round(swap_total / 2**20, 1)}


def temperatures(root: str = "/sys/class/hwmon") -> dict:
    """{'cpu': °C, 'apu': °C, 'nvme': °C} from hwmon (k10temp Tctl, amdgpu edge, nvme Composite)."""
    wanted = {"k10temp": ("cpu", "Tctl"), "amdgpu": ("apu", "edge"), "nvme": ("nvme", "Composite")}
    found = {}
    for hw in sorted(Path(root).glob("hwmon*")):
        name = _read(str(hw / "name")).strip()
        if name not in wanted or wanted[name][0] in found:
            continue
        key, label = wanted[name]
        for lab in sorted(hw.glob("temp*_label")):
            if _read(str(lab)).strip() == label:
                raw = _read(str(lab).replace("_label", "_input")).strip()
                if raw.isdigit():
                    found[key] = round(int(raw) / 1000, 1)
    return found


def default_interface() -> str | None:
    """The interface of the default route with the lowest metric (Nexus's LAN link)."""
    best = None
    for line in _read("/proc/net/route").splitlines()[1:]:
        f = line.split()
        if len(f) > 6 and f[1] == "00000000":
            metric = int(f[6])
            if best is None or metric < best[1]:
                best = (f[0], metric)
    return best[0] if best else None


def net_bytes(text: str, iface: str | None) -> tuple[int, int] | None:
    for line in text.splitlines():
        if ":" in line and line.split(":", 1)[0].strip() == iface:
            f = line.split(":", 1)[1].split()
            return int(f[0]), int(f[8])
    return None


def disk_sectors(text: str) -> tuple[int, int] | None:
    """(read, written) sectors summed over whole NVMe/SATA disks in /proc/diskstats."""
    read = written = 0
    seen = False
    for line in text.splitlines():
        f = line.split()
        if len(f) > 9 and re.fullmatch(r"nvme\d+n\d+|sd[a-z]+|vd[a-z]+", f[2]):
            read += int(f[5]); written += int(f[9]); seen = True
    return (read, written) if seen else None


# -- slow panels -----------------------------------------------------------------------------
def backup(path: Path = BACKUP_STATE, now: float | None = None) -> dict:
    """The last good encrypted copy of Nexus's private data (common/backup), as nexus-backup recorded it."""
    try:
        last = json.loads(path.read_text(encoding="utf-8"))
        hours = ((time.time() if now is None else now) - last["time"]) / 3600
    except (OSError, ValueError, KeyError, TypeError):
        return {"state": "none"}
    return {"state": "fresh" if hours < BACKUP_LATE_H else "late" if hours < BACKUP_OLD_H else "old",
            "time": last["time"], "files": last.get("files"), "size_mb": last.get("size_mb"),
            "databases": last.get("databases"), "problems": len(last.get("problems") or [])}


def disks() -> list[dict]:
    found, seen = [], set()
    for line in _read("/proc/mounts").splitlines():
        f = line.split()
        if len(f) < 3 or f[2] not in REAL_FS or f[0] in seen:
            continue
        seen.add(f[0])
        try:
            st = os.statvfs(f[1])
        except OSError:
            continue
        total, free = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
        found.append({"mount": f[1], "device": f[0], "fs": f[2], "total_gib": round(total / 2**30, 1),
                      "used_gib": round((total - free) / 2**30, 1),
                      "used_pct": round(100 * (total - free) / total) if total else 0})
    return found


def _hex_addr(text: str) -> str:
    addr, port = text.split(":")
    if len(addr) == 8:
        ip = ".".join(str(int(addr[i:i + 2], 16)) for i in (6, 4, 2, 0))
    else:
        words = [addr[i:i + 8] for i in range(0, 32, 8)]
        raw = b"".join(bytes.fromhex(w)[::-1] for w in words)
        ip = "::" if raw == bytes(16) else ("::1" if raw == bytes(15) + b"\x01" else
             (".".join(map(str, raw[12:])) if raw[:12] == bytes(10) + b"\xff\xff" else raw.hex()))
    return f"{ip}:{int(port, 16)}"


def listening(proc: str = "/proc") -> list[dict]:
    """Listening TCP sockets: [{'bind', 'ip', 'port', 'uid', 'inode'}]."""
    found = []
    for name in ("tcp", "tcp6"):
        for line in _read(f"{proc}/net/{name}").splitlines()[1:]:
            f = line.split()
            if len(f) > 9 and f[3] == "0A":
                bind = _hex_addr(f[1])
                ip, port = bind.rsplit(":", 1)
                found.append({"bind": bind, "ip": ip, "port": int(port), "uid": int(f[7]), "inode": f[9]})
    return found


def socket_owners(proc: str = "/proc") -> dict[str, int]:
    """socket inode -> pid, for every process whose fds we may read."""
    owners = {}
    for entry in os.scandir(proc):
        if not entry.name.isdigit():
            continue
        try:
            for fd in os.scandir(f"{entry.path}/fd"):
                try:
                    target = os.readlink(fd.path)
                except OSError:
                    continue
                if target.startswith("socket:["):
                    owners[target[8:-1]] = int(entry.name)
        except OSError:
            continue
    return owners


def hidden_processes(proc: str = "/proc") -> list[int]:
    """Our own processes whose fds we may list but not read (raised capabilities)."""
    uid, found = os.getuid(), []
    for entry in os.scandir(proc):
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
            fds = os.listdir(f"{entry.path}/fd")
            if fds:
                os.readlink(f"{entry.path}/fd/{fds[0]}")
        except PermissionError:
            found.append(int(entry.name))
        except OSError:
            continue
    return found


def unit_of(pid: int) -> str | None:
    """The innermost real service in the process's cgroup (not the user manager)."""
    units = [u for u in re.findall(r"/([^/\s]+\.service)", _read(f"/proc/{pid}/cgroup"))
             if not u.startswith("user@")]
    return units[-1] if units else None


def ports(unit_descriptions: dict[str, str] | None = None) -> dict:
    """Every listening port, LAN-reachable ones first; internal loopback CLI ports summarized."""
    descriptions = unit_descriptions or {}
    owners = socket_owners()
    by_port: dict[int, dict] = {}
    for s in listening():
        lan = not (s["ip"].startswith("127.") or s["ip"] == "::1")
        entry = by_port.setdefault(s["port"], {"port": s["port"], "binds": [], "lan": False,
                                                "user": None, "process": None, "unit": None, "what": None})
        entry["binds"].append(s["bind"])
        entry["lan"] = entry["lan"] or lan
        try:
            entry["user"] = entry["user"] or pwd.getpwuid(s["uid"]).pw_name
        except KeyError:
            entry["user"] = entry["user"] or str(s["uid"])
        pid = owners.get(s["inode"])
        if pid and not entry["process"]:
            entry["process"] = _read(f"/proc/{pid}/comm").strip() or None
            entry["unit"] = unit_of(pid)
    for entry in by_port.values():
        if not entry["unit"]:  # hidden owner: a unit whose description names the port
            for unit, text in descriptions.items():
                if re.search(rf"\b(?:port|:)\s*{entry['port']}\b", text):
                    entry["unit"] = unit
                    break
        entry["what"] = descriptions.get(entry["unit"] or "", None) or WELL_KNOWN.get(entry["port"])
        if not entry["process"] and entry["port"] in WELL_KNOWN:
            entry["process"] = WELL_KNOWN[entry["port"]].split(" ")[0]
    me = pwd.getpwuid(os.getuid()).pw_name
    hidden_ports = [e for e in by_port.values() if not e["process"] and not e["unit"] and e["user"] == me]
    if len(hidden_ports) == 1:  # by elimination: the one capability-raised unit not yet matched
        known = {e["unit"] for e in by_port.values() if e["unit"]}
        spare = sorted(({unit_of(pid) for pid in hidden_processes()} & set(descriptions)) - known)
        if len(spare) == 1:
            hidden_ports[0]["unit"] = spare[0]
            hidden_ports[0]["what"] = descriptions.get(spare[0])
    for entry in by_port.values():
        if not entry["process"] and entry["user"] == me:
            entry["process"] = "hidden"  # a capability-raised process of ours: its fds are closed to us
    public = [e for e in by_port.values() if e["lan"] or e["port"] < 32768 or e["unit"]]
    internal = [e for e in by_port.values() if e not in public]
    return {"ports": sorted(public, key=lambda e: (not e["lan"], e["port"])),
            "internal": {"count": len(internal),
                         "processes": sorted({e["process"] or "?" for e in internal})}}


def boots(limit: int = 8, reset_log: Path = RESET_LOG) -> list[dict]:
    """Recent boots, newest first; an ended boot with no clean shutdown is an unexpected reset."""
    rows = []
    for line in _run(["journalctl", "--list-boots", "--no-pager", "-q"], timeout=8).splitlines():
        f = line.split()
        if len(f) >= 10 and re.fullmatch(r"-?\d+", f[0]):
            rows.append({"index": int(f[0]), "boot_id": f[1],
                         "start": " ".join(f[3:5]), "end": " ".join(f[7:9])})
    rows = rows[-limit:][::-1]
    for row in rows:
        if row["index"] == 0:
            row["ended"] = "running"
            continue
        tail = _run(["journalctl", "-b", str(row["index"]), "-o", "cat", "--no-pager", "-n", "400"], timeout=8)
        clean = re.search(r"Shutting down|Reached target (?:reboot|poweroff|final|System Reboot|System Power Off)", tail)
        row["ended"] = "clean" if clean else "unexpected"
    unexpected = {r["boot_id"] for r in rows if r.get("ended") == "unexpected"}
    if unexpected:
        last = last_readings(reset_log, unexpected)
        for row in rows:
            if row["boot_id"] in last:
                row["last_reading"] = last[row["boot_id"]]
    return rows


def last_readings(path: Path, boot_ids: set[str]) -> dict[str, dict]:
    """The reset monitor's last record for each boot (ids compared without dashes)."""
    found: dict[str, dict] = {}
    try:
        with open(path, "rb") as stream:
            for raw in stream:
                match = _BOOT_ID.search(raw)
                if not match:
                    continue
                bid = match.group(1).decode("ascii").replace("-", "")
                if bid in boot_ids:
                    found[bid] = raw
    except OSError:
        return {}
    result = {}
    for bid, raw in found.items():
        try:
            r = json.loads(raw)
        except ValueError:
            continue
        gpu = r.get("gpu") or []
        result[bid] = {"time": r.get("time"), "uptime_s": r.get("uptime_s"),
                       "cpu_c": r.get("cpu_mC") and r["cpu_mC"] / 1000,
                       "apu_c": r.get("apu_mC") and r["apu_mC"] / 1000,
                       "nvme_c": r.get("nvme_mC") and r["nvme_mC"] / 1000,
                       "gpu_c": _float(gpu, 0), "gpu_w": _float(gpu, 1), "gpu_util": _float(gpu, 2)}
    return result


def _float(values: list, i: int) -> float | None:
    try:
        return float(values[i])
    except (IndexError, TypeError, ValueError):
        return None


def recent_work(hours: int = 24) -> dict:
    commits = []
    for line in _run(["git", "-C", str(NOOBIA), "log", "-8", "--format=%h%x1f%an%x1f%at%x1f%s"]).splitlines():
        parts = line.split("\x1f")
        if len(parts) == 4:
            commits.append({"hash": parts[0], "author": parts[1], "time": int(parts[2]), "subject": parts[3]})
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    try:
        changes = json.loads(_run([str(NOOBIA / "common/bin/forge-db"), "--json", "changes", "--since", since]) or "{}")
    except ValueError:
        changes = {}
    notes = sorted(changes.get("notes") or [], key=lambda n: n.get("created_at", ""), reverse=True)
    projects = sorted(changes.get("projects") or [], key=lambda p: p.get("last_modified") or "", reverse=True)
    return {"hours": hours, "commits": commits,
            "notes": [{"project": n.get("project_name"), "author": n.get("author"), "time": n.get("created_at"),
                       "note": (n.get("note") or "")[:220]} for n in notes[:6]],
            "notes_total": len(notes),
            "projects": [{"name": p.get("project_name"), "for": p.get("modified_for"),
                          "time": p.get("last_modified")} for p in projects[:8]]}


# -- sampler --------------------------------------------------------------------------------
class HostSampler:
    SLOW = {"backup": 60.0, "disks": 60.0, "ports": 60.0, "work": 60.0, "boots": 600.0}

    def __init__(self, interval: float = INTERVAL_S, unit_descriptions=None):
        self.interval = interval
        self.unit_descriptions = unit_descriptions or (lambda: {})
        self.lock = threading.Lock()
        self.history = {k: deque(maxlen=HISTORY_POINTS)
                        for k in ("t", "cpu", "mem", "temp", "net_in", "net_out", "disk_read", "disk_write")}
        self.snapshot: dict = {"ready": False}
        self._prev: dict = {}
        self._slow: dict = {}
        self._slow_at: dict = {}
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="host-sampler", daemon=True)

    def start(self) -> "HostSampler":
        self.thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _rate(self, key: str, value, now: float):
        previous = self._prev.get(key)
        self._prev[key] = (value, now)
        if not previous or value is None or previous[0] is None:
            return None
        dt = now - previous[1]
        return [(a - b) / dt for a, b in zip(value, previous[0])] if dt > 0 else None

    def sample(self) -> dict:
        now = time.time()
        busy, total = cpu_times(_read("/proc/stat"))
        cpu_delta = self._rate("cpu", (busy, total), now)
        cpu_pct = round(100 * cpu_delta[0] / cpu_delta[1], 1) if cpu_delta and cpu_delta[1] else None
        mem = meminfo(_read("/proc/meminfo"))
        temps = temperatures()
        iface = default_interface()
        net = self._rate("net", net_bytes(_read("/proc/net/dev"), iface), now)
        disk = self._rate("disk", disk_sectors(_read("/proc/diskstats")), now)
        load = _read("/proc/loadavg").split()[:3]
        uptime = float((_read("/proc/uptime").split() or ["0"])[0])
        descriptions = self.unit_descriptions()
        for key, every in self.SLOW.items():
            if key == "ports" and not descriptions and key in self._slow:
                continue  # wait for the services list so hidden ports can be named
            if now - self._slow_at.get(key, 0) >= every or (key == "ports" and descriptions
                                                             and not self._slow.get("named")):
                try:
                    if key == "ports":
                        self._slow["named"] = bool(descriptions)
                    self._slow[key] = (backup() if key == "backup" else
                                       disks() if key == "disks" else
                                       ports(descriptions) if key == "ports" else
                                       recent_work() if key == "work" else boots())
                except Exception as exc:  # noqa: BLE001 - one panel failing must not stop the rest
                    self._slow[key] = {"error": f"{type(exc).__name__}: {exc}"}
                self._slow_at[key] = now
        mib = 1 / 2**20
        vitals = {"cpu_pct": cpu_pct, "cores": os.cpu_count(), "load": [float(v) for v in load],
                  **mem, "temps": temps, "iface": iface, "uptime_s": round(uptime),
                  "net_in_mibs": net and round(net[0] * mib, 2), "net_out_mibs": net and round(net[1] * mib, 2),
                  "disk_read_mibs": disk and round(disk[0] * 512 * mib, 1),
                  "disk_write_mibs": disk and round(disk[1] * 512 * mib, 1)}
        with self.lock:
            h = self.history
            h["t"].append(round(now)); h["cpu"].append(cpu_pct); h["mem"].append(mem["mem_used_gib"])
            h["temp"].append(temps.get("cpu")); h["net_in"].append(vitals["net_in_mibs"])
            h["net_out"].append(vitals["net_out_mibs"]); h["disk_read"].append(vitals["disk_read_mibs"])
            h["disk_write"].append(vitals["disk_write_mibs"])
            self.snapshot = {"ready": True, "time": now, "interval_s": self.interval, "vitals": vitals,
                             "history": {k: list(v) for k, v in h.items()}, **self._slow}
        return self.snapshot

    def current(self) -> dict:
        with self.lock:
            return self.snapshot

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.sample()
            except Exception as exc:  # noqa: BLE001
                with self.lock:
                    self.snapshot = {**self.snapshot, "error": f"{type(exc).__name__}: {exc}"}
            self._stop.wait(self.interval)
