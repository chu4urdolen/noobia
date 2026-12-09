#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Read-only self-care & hardware diagnostics for your phone: check power/thermal attribution (battery mA, temp, CPU clocks, top CPU processes), audio/mic health (ALSA cards, speaker mute state, stale speaking.active), storage & UFS flash health (disk + inodes, biggest logs, UFS wear), and OpenRC service health (crashed/stuck services + recent dmesg errors). Actions: power, audio, storage, services, full.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["power","audio","storage","services","full"]}},"required":["action"],"additionalProperties":false},"timeout":20}
"""Drop-in read-only body/system diagnostics tool for Lynx / Noobia Alpine hosts.

Pure Python 3.11 stdlib. Shallow directory scans only (never recursive over /
or /var/lib). Strictly read-only: never modifies services, ALSA, or hardware.
"""

from __future__ import annotations

import glob
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


def _run(cmd: list[str], timeout: float = 5.0) -> tuple[int, str, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return 127, "", f"missing:{cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout:{cmd[0]}"
    except Exception as exc:
        return 1, "", str(exc)


def parse_kv_file(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def read_top_cpu_procs(limit: int = 5, sample_s: float = 0.25) -> list[dict]:
    """Sample /proc/<pid>/stat twice briefly to find top active CPU processes."""
    def snap() -> dict[int, tuple[int, str]]:
        res: dict[int, tuple[int, str]] = {}
        try:
            for entry in os.scandir("/proc"):
                if not entry.name.isdigit():
                    continue
                pid = int(entry.name)
                try:
                    stat = Path(entry.path, "stat").read_text(encoding="utf-8", errors="replace")
                    rparen = stat.rfind(")")
                    if rparen < 0:
                        continue
                    comm = stat[stat.find("(") + 1:rparen]
                    fields = stat[rparen + 2:].split()
                    if len(fields) >= 13:
                        ticks = int(fields[11]) + int(fields[12])
                        res[pid] = (ticks, comm)
                except OSError:
                    continue
        except OSError:
            pass
        return res

    s1 = snap()
    time.sleep(sample_s)
    s2 = snap()
    deltas = []
    for pid, (t2, comm) in s2.items():
        if pid in s1:
            dt = t2 - s1[pid][0]
            if dt > 0:
                deltas.append((dt, pid, comm))
    deltas.sort(reverse=True)
    return [{"pid": pid, "comm": comm, "cpu_ticks": dt} for dt, pid, comm in deltas[:limit]]


def action_power(battery_file: str = "/run/lynx/battery-last") -> dict:
    bat: dict = {}
    bp = Path(battery_file)
    if bp.is_file():
        kv = parse_kv_file(bp.read_text(encoding="utf-8", errors="replace"))
        for k in ("capacity_percent", "pack_voltage_mv", "gauge_current_ma_signed", "temperature_millidegrees_celsius"):
            if k in kv:
                try:
                    bat[k] = int(kv[k])
                except ValueError:
                    bat[k] = kv[k]

    hot_zones = []
    for z in sorted(glob.glob("/sys/class/thermal/thermal_zone*")):
        try:
            temp_mc = int(Path(z, "temp").read_text().strip())
            if temp_mc >= 35000:
                ztype = Path(z, "type").read_text().strip()
                hot_zones.append({"zone": ztype, "temp_c": round(temp_mc / 1000.0, 1)})
        except OSError:
            continue
    hot_zones.sort(key=lambda x: x["temp_c"], reverse=True)

    cpu_freqs = {}
    for p in sorted(glob.glob("/sys/devices/system/cpu/cpufreq/policy*/scaling_cur_freq")):
        try:
            pol = Path(p).parent.name
            khz = int(Path(p).read_text().strip())
            cpu_freqs[pol] = round(khz / 1000.0, 0)
        except OSError:
            continue

    loadavg = ""
    try:
        loadavg = Path("/proc/loadavg").read_text().strip()
    except OSError:
        pass

    return {
        "ok": True,
        "action": "power",
        "battery": bat,
        "warm_zones_c": hot_zones[:8],
        "cpu_mhz": cpu_freqs,
        "loadavg": loadavg,
        "top_cpu_procs": read_top_cpu_procs(5, 0.25),
    }


def parse_amixer_switch(text: str) -> str:
    m = re.search(r":\s*values=([^\r\n]+)", text)
    return m.group(1).strip() if m else "unknown"


def action_audio(speaking_file: str = "/run/lynx/speaking.active") -> dict:
    cards = ""
    try:
        cards = Path("/proc/asound/cards").read_text(encoding="utf-8", errors="replace").strip()
    except OSError as exc:
        cards = f"error:{exc}"

    switches = {}
    for ctl in ("Speaker_L_Mute_Switch", "Speaker_R_Mute_Switch"):
        rc, out, err = _run(["amixer", "-c0", "cget", f"name={ctl}"], timeout=3.0)
        switches[ctl] = parse_amixer_switch(out) if rc == 0 else f"err:{err.strip()}"

    sp = Path(speaking_file)
    speaking_info: dict = {"present": sp.exists()}
    if sp.exists():
        try:
            age_s = round(time.time() - sp.stat().st_mtime, 1)
            speaking_info["age_s"] = age_s
            speaking_info["stale"] = age_s > 90.0
        except OSError:
            pass

    issues = []
    if switches.get("Speaker_L_Mute_Switch") == "on" or switches.get("Speaker_R_Mute_Switch") == "on":
        issues.append("speakers_muted")
    if speaking_info.get("stale"):
        issues.append("speaking_active_stale")

    return {
        "ok": True,
        "action": "audio",
        "cards": cards,
        "switches": switches,
        "speaking_active": speaking_info,
        "issues": issues,
    }


def _fs_stats(path: str) -> dict:
    try:
        st = os.statvfs(path)
        total_mb = round((st.f_blocks * st.f_frsize) / (1024 * 1024), 1)
        free_mb = round((st.f_bavail * st.f_frsize) / (1024 * 1024), 1)
        used_pct = round(100.0 * (1.0 - (st.f_bavail / st.f_blocks)), 1) if st.f_blocks else 0.0
        inode_pct = round(100.0 * (1.0 - (st.f_favail / st.f_files)), 1) if st.f_files else 0.0
        return {"total_mb": total_mb, "free_mb": free_mb, "used_pct": used_pct, "inode_used_pct": inode_pct}
    except OSError as exc:
        return {"error": str(exc)}


def _largest_shallow(directory: str, limit: int = 5) -> list[dict]:
    items = []
    try:
        for entry in os.scandir(directory):
            if entry.is_file(follow_symlinks=False):
                try:
                    sz = entry.stat(follow_symlinks=False).st_size
                    items.append((sz, entry.name))
                except OSError:
                    continue
    except OSError:
        return []
    items.sort(reverse=True)
    return [{"name": n, "kb": round(sz / 1024.0, 1)} for sz, n in items[:limit]]


def action_storage() -> dict:
    ufs = {}
    for p in sorted(glob.glob("/sys/devices/platform/*.ufshci/health_descriptor/*")):
        try:
            ufs[Path(p).name] = Path(p).read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue

    job_counts = {"pending": 0, "running": 0, "done": 0}
    try:
        for entry in os.scandir("/var/lib/lynx-agent/jobs"):
            if entry.name.endswith(".pending"):
                job_counts["pending"] += 1
            elif entry.name.endswith(".running"):
                job_counts["running"] += 1
            elif entry.name.endswith(".done"):
                job_counts["done"] += 1
    except OSError:
        pass

    return {
        "ok": True,
        "action": "storage",
        "root_fs": _fs_stats("/"),
        "var_lib_fs": _fs_stats("/var/lib"),
        "largest_var_log": _largest_shallow("/var/log", 5),
        "agent_jobs": job_counts,
        "ufs_health": ufs,
    }


def parse_rc_status(text: str) -> dict:
    crashed, starting, stopped, failed = [], [], [], []
    for line in text.splitlines():
        m = re.match(r"^\s*([A-Za-z0-9_.-]+)\s+\[\s*([a-z]+)\b", line)
        if not m:
            continue
        svc, state = m.group(1), m.group(2)
        if state == "crashed":
            crashed.append(svc)
        elif state == "starting":
            starting.append(svc)
        elif state == "stopped":
            stopped.append(svc)
        elif state == "failed":
            failed.append(svc)
    return {"crashed": crashed, "starting": starting, "failed": failed, "stopped_count": len(stopped)}


def action_services() -> dict:
    rc_s, out_s, err_s = _run(["rc-status", "-a"], timeout=5.0)
    svcs = parse_rc_status(out_s) if rc_s == 0 else {"error": err_s.strip()}
    rc_d, out_d, _ = _run(["dmesg"], timeout=4.0)
    dmesg_errs = []
    if rc_d == 0:
        for line in out_d.splitlines():
            low = line.lower()
            if any(k in low for k in ("error", "fail", "panic", "oom", "hung_task", "watchdog")):
                dmesg_errs.append(line.strip()[:160])
    return {
        "ok": True,
        "action": "services",
        "openrc": svcs,
        "recent_dmesg_errors": dmesg_errs[-6:],
    }


def dispatch(req: dict) -> dict:
    action = str(req.get("action") or "").strip()
    if action == "power":
        return action_power()
    if action == "audio":
        return action_audio()
    if action == "storage":
        return action_storage()
    if action == "services":
        return action_services()
    if action == "full":
        return {
            "ok": True,
            "action": "full",
            "power": action_power(),
            "audio": action_audio(),
            "storage": action_storage(),
            "services": action_services(),
        }
    return {"ok": False, "error": f"unknown action {action!r}"}


def main() -> int:
    try:
        raw = sys.stdin.read().strip()
        req = json.loads(raw) if raw else {}
        if not isinstance(req, dict):
            raise ValueError("input must be a JSON object")
        out = dispatch(req)
    except Exception as exc:
        out = {"ok": False, "error": str(exc)}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
