#!/usr/bin/env python3
"""Machine vitals: one universal, read-only snapshot of a Linux machine, as JSON.

Runs anywhere Noobia has Python 3 (Nexus, a Raspberry Pi, Lynx's Alpine phone, a NanoPi),
with the standard library only and nothing to install. Run it locally:

    vitals.py [--sample 0.5]

or on another machine without copying anything there:

    ssh HOST python3 - --sample 0.5 < vitals.py

It reads /proc and /sys, sleeps `--sample` seconds to measure rates (CPU, per-process CPU,
network, disk I/O), and lists running services (systemd or OpenRC) and listening TCP ports.
Every probe is bounded and optional: a missing file or command just leaves its field out.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time

REAL_FS = {"ext4", "ext3", "ext2", "xfs", "btrfs", "vfat", "f2fs", "zfs", "exfat"}


def _read(path: str, default: str = "") -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return default


def _run(args: list, timeout: float = 3.0) -> str:
    if not shutil.which(args[0]):
        return ""
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


# -- counters read twice ---------------------------------------------------------------------------
def cpu_total() -> tuple:
    parts = _read("/proc/stat").split("\n", 1)[0].split()[1:]
    values = [int(v) for v in parts[:8]] if parts else [0]
    idle = values[3] + (values[4] if len(values) > 4 else 0) if len(values) > 3 else 0
    return sum(values), idle


def proc_times() -> dict:
    out = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        text = _read(f"/proc/{pid}/stat")
        if not text:
            continue
        try:
            close = text.rindex(")")
            comm = text[text.index("(") + 1:close]
            fields = text[close + 2:].split()
            out[int(pid)] = (comm, int(fields[11]) + int(fields[12]), int(fields[21]) * os.sysconf("SC_PAGE_SIZE"))
        except (ValueError, IndexError):
            continue
    return out


def net_counters() -> dict:
    out = {}
    for line in _read("/proc/net/dev").splitlines()[2:]:
        name, _, rest = line.partition(":")
        name = name.strip()
        f = rest.split()
        if name and name != "lo" and len(f) >= 9:
            out[name] = (int(f[0]), int(f[8]))
    return out


def disk_counters() -> dict:
    out = {}
    for line in _read("/proc/diskstats").splitlines():
        f = line.split()
        if len(f) < 10:
            continue
        name = f[2]
        if name.startswith(("loop", "ram", "zram", "dm-")):
            continue
        whole = os.path.exists(f"/sys/block/{name}")
        if whole:
            out[name] = (int(f[5]) * 512, int(f[9]) * 512)
    return out


# -- single reads -----------------------------------------------------------------------------------
def memory() -> dict:
    info = {}
    for line in _read("/proc/meminfo").splitlines():
        key, _, rest = line.partition(":")
        try:
            info[key] = int(rest.split()[0]) * 1024
        except (IndexError, ValueError):
            pass
    gib = 1024 ** 3
    total = info.get("MemTotal", 0)
    avail = info.get("MemAvailable", info.get("MemFree", 0))
    return {"total_gib": round(total / gib, 2), "used_gib": round((total - avail) / gib, 2),
            "used_pct": round(100 * (total - avail) / total, 1) if total else None,
            "swap_total_gib": round(info.get("SwapTotal", 0) / gib, 2),
            "swap_used_gib": round((info.get("SwapTotal", 0) - info.get("SwapFree", 0)) / gib, 2)}


def temperatures() -> dict:
    temps = {}
    root = "/sys/class/hwmon"
    for hw in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        name = _read(f"{root}/{hw}/name").strip() or hw
        for entry in os.listdir(f"{root}/{hw}"):
            if entry.startswith("temp") and entry.endswith("_input"):
                try:
                    value = int(_read(f"{root}/{hw}/{entry}").strip()) / 1000
                except ValueError:
                    continue
                if -40 < value < 150:
                    temps[name] = max(temps.get(name, value), value)
    root = "/sys/class/thermal"
    for zone in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        if not zone.startswith("thermal_zone"):
            continue
        kind = _read(f"{root}/{zone}/type").strip() or zone
        try:
            value = int(_read(f"{root}/{zone}/temp").strip()) / 1000
        except ValueError:
            continue
        if -40 < value < 150 and kind not in temps:
            temps[kind] = value
    return {k: round(v, 1) for k, v in sorted(temps.items(), key=lambda kv: -kv[1])[:12]}


def battery() -> dict | None:
    """The machine's own battery: the standard power_supply class (peripherals such as a
    wireless mouse report scope=Device and are skipped), else a fuel-gauge
    `battery_snapshot` (key=value) as Lynx's kernel exposes it."""
    root = "/sys/class/power_supply"
    for supply in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        base = f"{root}/{supply}"
        if _read(f"{base}/type").strip() != "Battery" or _read(f"{base}/scope").strip() == "Device":
            continue
        out = {"name": supply, "status": _read(f"{base}/status").strip() or None}
        for key, name, scale in (("capacity", "capacity", 1), ("voltage_now", "voltage_v", 1e6),
                                 ("current_now", "current_ma", 1e3), ("temp", "temp", 10)):
            raw = _read(f"{base}/{key}").strip()
            try:
                out[name] = round(int(raw) / scale, 2)
            except ValueError:
                pass
        if "capacity" in out:
            return out
    root = "/sys/bus/i2c/devices"
    for dev in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        raw = _read(f"{root}/{dev}/battery_snapshot")
        if not raw:
            continue
        g = dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
        def num(key, scale=1.0):
            try:
                return round(int(g[key]) / scale, 2)
            except (KeyError, ValueError):
                return None
        current = num("gauge_current_ma_signed")
        return {"name": f"gauge {dev}", "capacity": num("capacity_percent"),
                "status": None if current is None else ("Charging" if current > 0 else "Discharging"),
                "current_ma": current, "voltage_v": num("pack_voltage_mv", 1000),
                "temp": num("temperature_millidegrees_celsius", 1000)}
    return None


def disks() -> list:
    out, seen = [], set()
    for line in _read("/proc/mounts").splitlines():
        f = line.split()
        if len(f) < 3 or f[2] not in REAL_FS or f[0] in seen:
            continue
        seen.add(f[0])
        try:
            st = os.statvfs(f[1])
        except OSError:
            continue
        total = st.f_blocks * st.f_frsize
        free = st.f_bavail * st.f_frsize
        if total:
            out.append({"mount": f[1], "device": f[0], "total_gib": round(total / 1024 ** 3, 1),
                        "used_pct": round(100 * (total - free) / total)})
    return out[:8]


def listening_ports() -> list:
    ports = set()
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        for line in _read(name).splitlines()[1:]:
            f = line.split()
            if len(f) > 3 and f[3] == "0A":
                try:
                    ports.add(int(f[1].rsplit(":", 1)[1], 16))
                except (IndexError, ValueError):
                    pass
    return sorted(ports)


def services() -> dict:
    """Running services: systemd system and user units, or OpenRC."""
    if shutil.which("systemctl"):
        out = {"manager": "systemd", "running": [], "failed": []}
        for scope in ([], ["--user"]):
            text = _run(["systemctl", *scope, "list-units", "--type=service", "--all", "--no-legend",
                         "--plain", "--no-pager"])
            for line in text.splitlines():
                f = line.split(None, 4)
                if len(f) < 4 or not f[0].endswith(".service"):
                    continue
                name = f[0][:-8] + (" (user)" if scope else "")
                if f[3] == "running":
                    out["running"].append(name)
                elif f[2] == "failed":
                    out["failed"].append(name)
        return out
    if shutil.which("rc-status"):
        out = {"manager": "openrc", "running": [], "failed": []}
        for line in _run(["rc-status", "-a", "-C"]).splitlines():
            f = line.split()
            if len(f) >= 3 and f[1] == "[":
                state = f[2]
                if state == "started":
                    out["running"].append(f[0])
                elif state in ("crashed", "stopped") and line.strip():
                    if state == "crashed":
                        out["failed"].append(f[0])
        out["running"] = sorted(set(out["running"]))
        return out
    return {"manager": None, "running": [], "failed": []}


def gpu() -> list | None:
    text = _run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
                 "--format=csv,noheader,nounits"], timeout=3)
    rows = []
    for line in text.splitlines():
        f = [x.strip() for x in line.split(",")]
        if len(f) == 6:
            def num(v):
                try:
                    return float(v)
                except ValueError:
                    return None
            rows.append({"name": f[0], "util_pct": num(f[1]), "mem_used_mib": num(f[2]),
                         "mem_total_mib": num(f[3]), "temp": num(f[4]), "power_w": num(f[5])})
    return rows or None


def identity() -> dict:
    model = (_read("/proc/device-tree/model").strip("\x00\n ")
             or _read("/sys/class/dmi/id/product_name").strip())
    pretty = ""
    for line in _read("/etc/os-release").splitlines():
        if line.startswith("PRETTY_NAME="):
            pretty = line.split("=", 1)[1].strip('"')
    try:
        up = float(_read("/proc/uptime").split()[0])
    except (IndexError, ValueError):
        up = None
    return {"hostname": socket.gethostname(), "model": model or None, "os": pretty or platform.system(),
            "kernel": platform.release(), "arch": platform.machine(), "cores": os.cpu_count(),
            "uptime_s": int(up) if up is not None else None,
            "load": [round(x, 2) for x in os.getloadavg()] if hasattr(os, "getloadavg") else None}


def snapshot(sample_s: float = 0.5) -> dict:
    t0 = time.time()
    c0, n0, d0, p0 = cpu_total(), net_counters(), disk_counters(), proc_times()
    time.sleep(max(0.1, sample_s))
    c1, n1, d1, p1 = cpu_total(), net_counters(), disk_counters(), proc_times()
    dt = time.time() - t0
    total = c1[0] - c0[0]
    cpu_pct = round(100 * (1 - (c1[1] - c0[1]) / total), 1) if total > 0 else None
    hz = os.sysconf("SC_CLK_TCK")
    top = []
    for pid, (comm, ticks, rss) in p1.items():
        before = p0.get(pid)
        if before and before[0] == comm:
            pct = 100 * (ticks - before[1]) / hz / dt
            if pct > 0.5:
                top.append({"pid": pid, "name": comm, "cpu_pct": round(pct, 1), "rss_mib": round(rss / 2 ** 20)})
    top.sort(key=lambda r: -r["cpu_pct"])
    net = {}
    for name, (rx, tx) in n1.items():
        if name in n0:
            net[name] = {"rx_kbps": round((rx - n0[name][0]) * 8 / 1000 / dt, 1),
                         "tx_kbps": round((tx - n0[name][1]) * 8 / 1000 / dt, 1)}
    io = {name: {"read_kbs": round((r - d0[name][0]) / 1024 / dt, 1), "write_kbs": round((w - d0[name][1]) / 1024 / dt, 1)}
          for name, (r, w) in d1.items() if name in d0}
    out = {"time": time.time(), **identity(), "cpu_pct": cpu_pct, "memory": memory(),
           "temps": temperatures(), "disks": disks(), "net": net, "disk_io": io,
           "top": top[:8], "processes": len(p1), "services": services(), "ports": listening_ports()}
    bat = battery()
    if bat:
        out["battery"] = bat
    mode = _read("/var/lib/noobia/power-mode").strip()
    if mode:
        out["power_mode"] = mode
    g = gpu()
    if g:
        out["gpu"] = g
    return out


def main(argv: list) -> int:
    sample = 0.5
    if "--sample" in argv:
        try:
            sample = float(argv[argv.index("--sample") + 1])
        except (IndexError, ValueError):
            print(json.dumps({"error": "--sample needs seconds"}))
            return 2
    print(json.dumps(snapshot(sample), separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
