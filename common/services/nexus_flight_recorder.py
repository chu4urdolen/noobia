#!/usr/bin/env python3
"""Nexus 1-second Black-Box Flight Recorder (power, GPU, PCIe AER, UPS, board).

Runs alongside gpu_monitor.sh (keeping /var/log/noobia_gpu/*.csv intact for
Aigel and host_stats.py) to capture the exact final seconds before any
unexpected hardware reset:

  - 1 Hz monotonic sampling with os.fdatasync() to a bounded rotating JSONL log
    (/var/log/noobia_gpu/flight_recorder.jsonl, rotates at 5 MiB -> .jsonl.1).
  - GPU: power, limit, util, mem util, temp, VRAM, fan %, clocks, pstate,
    PCIe gen/width, throttle reasons (single nvidia-smi call).
  - PCIe AER counters: GPU + upstream root port (correctable/nonfatal/fatal).
  - UPS: live NUT upsd telemetry over a persistent TCP socket (127.0.0.1:3493).
  - Motherboard: nct6687 + k10temp temps, fans, and voltage rails (pure sysfs).
  - Kernel error watcher thread: tails `journalctl -kf -o cat -n 0` for
    NVRM/Xid/AER/PCIe/MCE/EDAC/Hardware Error/watchdog/thermal/panic.
  - Off-box UDP mirror: sends each JSON line as one non-blocking UDP datagram
    to Argus's Pi (default 192.168.100.105:19112) so evidence survives an
    instant power-good drop even if local disk buffers do not flush.
  - Auto post-reset incident bundle on startup if the prior boot lacked a
    SHUTDOWN event.
"""

from __future__ import annotations

import argparse
from collections import deque
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import threading
import time

DEFAULT_LOG_DIR = Path("/var/log/noobia_gpu")
DEFAULT_UDP_TARGET = "192.168.100.105:19112"
DEFAULT_UPS_NAME = "nexus-ups"
MAX_LOG_BYTES = 5 * 1024 * 1024  # 5 MiB per file (x2 rotated = 10 MiB max)

KERNEL_ERR_RE = re.compile(
    r"NVRM|Xid|AER|PCIe Bus Error|MCE|EDAC|Hardware Error|GHES|watchdog|thermal|overheat|panic|fatal",
    re.IGNORECASE,
)


def _f(raw: str | None) -> float | None:
    if raw is None:
        return None
    s = raw.strip()
    if not s or s.startswith("[") or s.upper() == "N/A":
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _i(raw: str | None) -> int | None:
    v = _f(raw)
    return int(round(v)) if v is not None else None


def parse_nvidia_smi(line: str) -> dict:
    """Parse one CSV line from nvidia-smi --query-gpu=... --format=csv,noheader,nounits."""
    parts = [p.strip() for p in line.strip().split(",")]
    if len(parts) < 13:
        return {}
    return {
        "power_w": _f(parts[0]),
        "limit_w": _f(parts[1]),
        "util_pct": _i(parts[2]),
        "mem_util_pct": _i(parts[3]),
        "temp_c": _i(parts[4]),
        "vram_mb": _i(parts[5]),
        "fan_pct": _i(parts[6]),
        "clk_gr_mhz": _i(parts[7]),
        "clk_mem_mhz": _i(parts[8]),
        "pstate": parts[9] if parts[9] and not parts[9].startswith("[") else None,
        "pcie_gen": _i(parts[10]),
        "pcie_width": _i(parts[11]),
        "throttle": parts[12] if parts[12] and not parts[12].startswith("[") else None,
    }


def read_gpu() -> dict:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=power.draw,power.limit,utilization.gpu,utilization.memory,"
                "temperature.gpu,memory.used,fan.speed,clocks.gr,clocks.mem,pstate,"
                "pcie.link.gen.current,pcie.link.width.current,clocks_event_reasons.active",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=2.5,
        )
        first = out.splitlines()[0] if out.strip() else ""
        return parse_nvidia_smi(first)
    except Exception:  # noqa: BLE001
        return {}


def find_gpu_pci_paths() -> list[tuple[str, Path]]:
    """Return [(label, sysfs_dir), ...] for the NVIDIA GPU and its upstream root port."""
    paths: list[tuple[str, Path]] = []
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=pci.bus_id", "--format=csv,noheader"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=2.5,
        ).strip()
        if not out:
            return paths
        bus_id = out.splitlines()[0].strip().lower()
        if bus_id.startswith("00000000:"):
            bus_id = "0000:" + bus_id[len("00000000:"):]
        gpu_dir = Path("/sys/bus/pci/devices") / bus_id
        if gpu_dir.exists():
            paths.append(("gpu", gpu_dir))
            parent = gpu_dir.resolve().parent
            if (parent / "aer_dev_correctable").exists():
                paths.append(("root", parent))
    except Exception:  # noqa: BLE001
        pass
    return paths


def parse_aer_total(text: str) -> int | None:
    for line in text.splitlines():
        if line.startswith("TOTAL_ERR_"):
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                return int(parts[1])
    return None


def read_aer(pci_paths: list[tuple[str, Path]]) -> dict:
    res: dict[str, int] = {}
    for label, p in pci_paths:
        for short, fname in (
            ("cor", "aer_dev_correctable"),
            ("nf", "aer_dev_nonfatal"),
            ("fat", "aer_dev_fatal"),
        ):
            fp = p / fname
            if fp.exists():
                try:
                    val = parse_aer_total(fp.read_text())
                    if val is not None:
                        res[f"{label}_{short}"] = val
                except OSError:
                    pass
    return res


def read_hwmon() -> dict:
    """Read k10temp CPU temp and nct6687 fans, board temps, and voltage rails."""
    out: dict = {}
    hwmon_root = Path("/sys/class/hwmon")
    if not hwmon_root.exists():
        return out
    for d in sorted(hwmon_root.iterdir()):
        try:
            name = (d / "name").read_text().strip()
        except OSError:
            continue
        if name == "k10temp":
            try:
                out["cpu_c"] = round(int((d / "temp1_input").read_text().strip()) / 1000.0, 1)
            except (OSError, ValueError):
                pass
        elif name == "nct6687":
            try:
                out["cpu_fan"] = int((d / "fan1_input").read_text().strip())
            except (OSError, ValueError):
                pass
            try:
                out["sys_fan"] = int((d / "fan3_input").read_text().strip())
            except (OSError, ValueError):
                pass
            temps = []
            for tf in sorted(d.glob("temp*_input")):
                try:
                    v = int(tf.read_text().strip()) / 1000.0
                    if 0.0 < v < 130.0:
                        temps.append(v)
                except (OSError, ValueError):
                    pass
            if temps:
                out["board_max_c"] = round(max(temps), 1)
            for idx, key in ((0, "vin0_mv"), (4, "vin4_mv"), (8, "vcc_mv"), (9, "vtt_mv")):
                vf = d / f"in{idx}_input"
                if vf.exists():
                    try:
                        out[key] = int(vf.read_text().strip())
                    except (OSError, ValueError):
                        pass
    return out


def parse_nut_list_var(text: str) -> dict:
    """Parse NUT upsd `LIST VAR <ups>` response lines into compact UPS fields."""
    raw: dict[str, str] = {}
    for line in text.splitlines():
        if not line.startswith("VAR "):
            continue
        # VAR <ups> <var> "<val>"
        m = re.match(r'^VAR\s+\S+\s+(\S+)\s+"(.*)"$', line)
        if m:
            raw[m.group(1)] = m.group(2).strip()
    if not raw:
        return {}
    return {
        "st": raw.get("ups.status") or None,
        "in_v": _f(raw.get("input.voltage")),
        "out_v": _f(raw.get("output.voltage")),
        "load": _i(raw.get("ups.load")),
        "bat": _i(raw.get("battery.charge")),
        "bat_v": _f(raw.get("battery.voltage")),
        "freq": _f(raw.get("input.frequency")),
        "temp_c": _f(raw.get("ups.temperature")),
    }


class NutClient:
    """Lightweight persistent TCP client for local NUT upsd (127.0.0.1:3493)."""

    def __init__(self, ups_name: str = DEFAULT_UPS_NAME, host: str = "127.0.0.1", port: int = 3493):
        self.ups_name = ups_name
        self.host = host
        self.port = port
        self._sock: socket.socket | None = None
        self._rfile = None

    def close(self) -> None:
        for obj in (self._rfile, self._sock):
            if obj is not None:
                try:
                    obj.close()
                except OSError:
                    pass
        self._rfile = None
        self._sock = None

    def _connect(self) -> None:
        self.close()
        s = socket.create_connection((self.host, self.port), timeout=1.5)
        s.settimeout(1.5)
        self._sock = s
        self._rfile = s.makefile("r", encoding="utf-8", errors="replace")

    def read(self) -> dict:
        for _ in range(2):
            try:
                if self._sock is None:
                    self._connect()
                assert self._sock is not None and self._rfile is not None
                self._sock.sendall(f"LIST VAR {self.ups_name}\n".encode("ascii"))
                lines = []
                while True:
                    line = self._rfile.readline()
                    if not line:
                        raise ConnectionError("EOF from upsd")
                    line = line.rstrip("\r\n")
                    if line.startswith("END LIST VAR") or line.startswith("ERR "):
                        break
                    lines.append(line)
                return parse_nut_list_var("\n".join(lines))
            except OSError:
                self.close()
        return {}


class FlightWriter:
    """Crash-safe rotating JSONL writer with fdatasync and optional UDP mirror."""

    def __init__(self, log_dir: Path, udp_target: str | None = None, max_bytes: int = MAX_LOG_BYTES):
        self.log_dir = log_dir
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.log_dir / "flight_recorder.jsonl"
        self.backup_path = self.log_dir / "flight_recorder.jsonl.1"
        self.max_bytes = max_bytes
        self.lock = threading.Lock()
        self._fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        self._udp_addr: tuple[str, int] | None = None
        self._udp_sock: socket.socket | None = None
        if udp_target and ":" in udp_target:
            host, _, port_s = udp_target.rpartition(":")
            try:
                self._udp_addr = (host, int(port_s))
                self._udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self._udp_sock.setblocking(False)
            except (ValueError, OSError):
                self._udp_addr = None
                self._udp_sock = None

    def _rotate_if_needed(self) -> None:
        try:
            if os.fstat(self._fd).st_size >= self.max_bytes:
                os.close(self._fd)
                if self.backup_path.exists():
                    self.backup_path.unlink()
                self.path.replace(self.backup_path)
                self._fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        except OSError:
            pass

    def write(self, record: dict) -> None:
        payload = (json.dumps(record, separators=(",", ":")) + "\n").encode("utf-8")
        with self.lock:
            self._rotate_if_needed()
            os.write(self._fd, payload)
            os.fdatasync(self._fd)
        if self._udp_sock is not None and self._udp_addr is not None:
            try:
                self._udp_sock.sendto(payload, self._udp_addr)
            except OSError:
                pass

    def close(self) -> None:
        with self.lock:
            try:
                os.close(self._fd)
            except OSError:
                pass
        if self._udp_sock is not None:
            try:
                self._udp_sock.close()
            except OSError:
                pass


def maybe_write_incident_bundle(log_dir: Path) -> Path | None:
    """If the previous flight_recorder.jsonl did not end with SHUTDOWN, archive an incident report."""
    log_path = log_dir / "flight_recorder.jsonl"
    if not log_path.exists() or log_path.stat().st_size == 0:
        return None
    tail: deque[str] = deque(maxlen=60)
    try:
        with log_path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                s = line.strip()
                if s:
                    tail.append(s)
    except OSError:
        return None
    if not tail:
        return None
    try:
        last = json.loads(tail[-1])
    except json.JSONDecodeError:
        last = {}
    if last.get("ev") == "SHUTDOWN":
        return None

    stamp = time.strftime("%Y-%m-%dT%H-%M-%SZ", time.gmtime())
    out_path = log_dir / f"incident-{stamp}.txt"
    sections = [f"# Nexus unexpected reset incident bundle ({stamp})\n"]
    sections.append("## Last 60s of flight_recorder.jsonl\n" + "\n".join(tail) + "\n")

    for title, cmd in (
        ("Previous boot kernel hardware errors (-b -1 -k)", ["journalctl", "-k", "-b", "-1", "--no-pager"]),
        ("Previous boot journal tail (-b -1 -n 30)", ["journalctl", "-b", "-1", "-n", "30", "--no-pager"]),
    ):
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            body = res.stdout
            if "-k" in cmd:
                matches = [ln for ln in body.splitlines() if KERNEL_ERR_RE.search(ln)]
                body = "\n".join(matches[-40:]) if matches else "(no matching kernel hardware errors)"
            sections.append(f"## {title}\n{body.strip()}\n")
        except Exception as exc:  # noqa: BLE001
            sections.append(f"## {title}\n(error reading journal: {exc})\n")

    pstore = Path("/sys/fs/pstore")
    try:
        pfiles = sorted(p.name for p in pstore.iterdir()) if pstore.exists() else []
    except OSError:
        pfiles = ["(unreadable without root)"]
    sections.append(f"## /sys/fs/pstore\n{', '.join(pfiles) if pfiles else '(empty)'}\n")

    try:
        out_path.write_text("\n".join(sections), encoding="utf-8")
        return out_path
    except OSError:
        return None


def kernel_error_watcher(writer: FlightWriter, stop_ev: threading.Event) -> None:
    """Tail kernel journal for hardware/NVRM/AER/MCE errors and stamp inline events."""
    try:
        proc = subprocess.Popen(
            ["journalctl", "-kf", "-o", "cat", "-n", "0"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
    except OSError:
        return
    try:
        assert proc.stdout is not None
        while not stop_ev.is_set():
            line = proc.stdout.readline()
            if not line:
                break
            if KERNEL_ERR_RE.search(line):
                writer.write({
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "t": round(time.time(), 2),
                    "ev": "KERNEL_ERR",
                    "msg": line.strip()[:260],
                })
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()


def main() -> int:
    ap = argparse.ArgumentParser(description="Nexus 1-second Black-Box Flight Recorder")
    ap.add_argument("--log-dir", default=str(DEFAULT_LOG_DIR))
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--udp-target", default=os.environ.get("NEXUS_FLIGHT_UDP", DEFAULT_UDP_TARGET))
    ap.add_argument("--ups-name", default=os.environ.get("NEXUS_UPS_NAME", DEFAULT_UPS_NAME))
    ap.add_argument("--once", action="store_true", help="collect one sample and exit")
    args = ap.parse_args()

    log_dir = Path(args.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    if not args.once:
        inc = maybe_write_incident_bundle(log_dir)
        if inc:
            print(f"nexus-flight-recorder: wrote incident bundle {inc}", flush=True)

    writer = FlightWriter(log_dir, udp_target=args.udp_target or None)
    nut = NutClient(args.ups_name)
    pci_paths = find_gpu_pci_paths()
    stop_ev = threading.Event()

    def _handle_stop(signum, _frame):
        stop_ev.set()

    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)

    if not args.once:
        writer.write({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "t": round(time.time(), 2), "ev": "BOOT"})
        watcher = threading.Thread(target=kernel_error_watcher, args=(writer, stop_ev), daemon=True)
        watcher.start()

    try:
        while not stop_ev.is_set():
            t_start = time.monotonic()
            rec = {
                "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "t": round(time.time(), 2),
                "gpu": read_gpu(),
                "aer": read_aer(pci_paths),
                "ups": nut.read(),
                "hw": read_hwmon(),
            }
            writer.write(rec)
            if args.once:
                break
            elapsed = time.monotonic() - t_start
            wait_s = max(0.05, args.interval - elapsed)
            stop_ev.wait(wait_s)
    finally:
        if not args.once:
            writer.write({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "t": round(time.time(), 2), "ev": "SHUTDOWN"})
        nut.close()
        writer.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
