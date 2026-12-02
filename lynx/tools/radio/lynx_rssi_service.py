#!/usr/bin/env python3
"""Lynx 1 Hz RSSI Monitor Service (lynx-rssi).

Measures signal strength every 1.0 s across Lynx's active radio interfaces:
- Wi-Fi (wlan0): /proc/net/wireless + `iw dev wlan0 link` (fast, <5 ms).
- Bluetooth / BLE (hci*): /sys/class/bluetooth/hci* + connected device RSSI when up.
- Cellular / 5G (ccmni0 + MD1 baseband state): passive sysfs check.

Writes atomic JSON snapshot to /run/lynx/rssi.json (mode 0644).
Emits `NOOBIA P2 radio rssi.change` via syslog (LOG_USER/LOG_NOTICE, ident=noobia-sense)
ONLY on meaningful events (not raw RSSI history):
- Home SSID (Noobia) drops below -55 dBm (hysteresis clears at >= -51 dBm).
- Any interface shifts by >= 10 dBm (60 s cooldown) or changes link/operstate.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import syslog
import time
from typing import Any

SNAPSHOT_PATH = Path(os.environ.get("LYNX_RSSI_SNAPSHOT", "/run/lynx/rssi.json"))
WIFI_IFACE = os.environ.get("LYNX_WIFI_IFACE", "wlan0")
HOME_SSID = os.environ.get("LYNX_HOME_SSID", "Noobia")
HOME_LOW_DBM = int(os.environ.get("LYNX_HOME_LOW_DBM", "-55"))
HOME_RECOVER_DBM = int(os.environ.get("LYNX_HOME_RECOVER_DBM", "-51"))
RSSI_INTERVAL_S = float(os.environ.get("LYNX_RSSI_INTERVAL_S", "1.0"))
RSSI_DELTA_DBM = int(os.environ.get("LYNX_RSSI_DELTA_DBM", "10"))
RSSI_COOLDOWN_S = float(os.environ.get("LYNX_RSSI_COOLDOWN_S", "60.0"))

_RUNNING = True


def _handle_signal(_signum: int, _frame: Any) -> None:
    global _RUNNING
    _RUNNING = False


def emit_sense(priority: int, sense_name: str, event: str,
               fields: dict[str, Any], text: str) -> None:
    """Emit a NOOBIA syslog line at LOG_USER/LOG_NOTICE (captured by BusyBox syslogd)."""
    parts = [f"NOOBIA P{priority} {sense_name} {event}"]
    for k, v in fields.items():
        if v is None:
            continue
        s = str(v).replace(" ", "_").replace("|", "/")
        parts.append(f"{k}={s}")
    line = " ".join(parts) + f" | {text}"
    try:
        syslog.openlog(ident="noobia-sense", facility=syslog.LOG_USER)
        syslog.syslog(syslog.LOG_NOTICE, line)
    except Exception:
        pass


def freq_to_channel(freq_mhz: int) -> tuple[str, int]:
    if 2412 <= freq_mhz <= 2472:
        return ("2.4GHz", (freq_mhz - 2407) // 5)
    if freq_mhz == 2484:
        return ("2.4GHz", 14)
    if 5170 <= freq_mhz <= 5835:
        return ("5GHz", (freq_mhz - 5000) // 5)
    if 5955 <= freq_mhz <= 7115:
        return ("6GHz", (freq_mhz - 5950) // 5)
    return ("other", 0)


def parse_proc_net_wireless(text: str, iface: str = WIFI_IFACE) -> int | None:
    for line in text.splitlines():
        if ":" not in line:
            continue
        name, rest = line.split(":", 1)
        if name.strip() != iface:
            continue
        cols = rest.split()
        if len(cols) >= 3:
            try:
                raw = float(cols[2].rstrip("."))
            except ValueError:
                return None
            if raw == 0:
                return None
            dbm = int(round(raw - 256)) if raw > 0 else int(round(raw))
            if -120 <= dbm <= 0:
                return dbm
    return None


def parse_iw_link(text: str) -> dict[str, Any]:
    if not text or "Not connected." in text:
        return {"connected": False, "rssi_dbm": None, "ssid": None, "bssid": None, "freq_mhz": None}
    bssid_m = re.search(r"Connected to ([0-9a-fA-F:]{17})", text)
    ssid_m = re.search(r"^\s*SSID:\s*(.+)$", text, re.MULTILINE)
    freq_m = re.search(r"^\s*freq:\s*([0-9.]+)", text, re.MULTILINE)
    sig_m = re.search(r"^\s*signal:\s*(-?\d+)\s*dBm", text, re.MULTILINE)
    freq = int(float(freq_m.group(1))) if freq_m else None
    band, ch = freq_to_channel(freq) if freq else (None, None)
    return {
        "connected": True,
        "bssid": bssid_m.group(1).lower() if bssid_m else None,
        "ssid": ssid_m.group(1).strip() if ssid_m else None,
        "freq_mhz": freq,
        "band": band,
        "channel": ch,
        "rssi_dbm": int(sig_m.group(1)) if sig_m else None,
    }


def read_wifi_rssi(iface: str = WIFI_IFACE) -> dict[str, Any]:
    info: dict[str, Any] = {"iface": iface, "connected": False, "rssi_dbm": None}
    try:
        proc = subprocess.run(["iw", "dev", iface, "link"], capture_output=True, text=True, timeout=1.5)
        if proc.returncode == 0:
            info.update(parse_iw_link(proc.stdout))
    except (OSError, subprocess.TimeoutExpired):
        pass
    if info.get("rssi_dbm") is None:
        try:
            raw = Path("/proc/net/wireless").read_text(encoding="utf-8", errors="replace")
            dbm = parse_proc_net_wireless(raw, iface)
            if dbm is not None:
                info["rssi_dbm"] = dbm
                info["connected"] = True
        except OSError:
            pass
    return info


def read_bt_rssi() -> dict[str, Any]:
    bt_root = Path("/sys/class/bluetooth")
    adapters = sorted(p.name for p in bt_root.glob("hci*")) if bt_root.is_dir() else []
    if not adapters:
        return {"present": False, "adapters": [], "devices": []}
    devices: list[dict[str, Any]] = []
    try:
        proc = subprocess.run(["bluetoothctl", "devices", "Connected"], capture_output=True, text=True, timeout=1.2)
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                m = re.match(r"^Device\s+([0-9A-Fa-f:]{17})\s*(.*)$", line.strip())
                if not m:
                    continue
                mac, name = m.group(1), m.group(2).strip() or m.group(1)
                rssi = None
                try:
                    info_p = subprocess.run(["bluetoothctl", "info", mac], capture_output=True, text=True, timeout=1.0)
                    m_r = re.search(r"RSSI:\s*(?:0x[0-9a-fA-F]+\s*\()?(-?\d+)\)?", info_p.stdout)
                    if m_r:
                        rssi = int(m_r.group(1))
                except (OSError, subprocess.TimeoutExpired):
                    pass
                devices.append({"mac": mac, "name": name, "rssi_dbm": rssi})
    except (OSError, subprocess.TimeoutExpired):
        pass
    return {"present": True, "adapters": adapters, "devices": devices}


def read_cellular_rssi() -> dict[str, Any]:
    operstate = "absent"
    carrier = None
    p_op = Path("/sys/class/net/ccmni0/operstate")
    p_car = Path("/sys/class/net/ccmni0/carrier")
    if p_op.is_file():
        try:
            operstate = p_op.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            pass
    if p_car.is_file():
        try:
            carrier = p_car.read_text(encoding="utf-8", errors="replace").strip() == "1"
        except OSError:
            pass
    md_state = "unknown"
    for cand in (Path("/sys/kernel/ccci/boot"), Path("/sys/devices/platform/1000d000.toprgu/md_state")):
        if cand.is_file():
            try:
                md_state = cand.read_text(encoding="utf-8", errors="replace").strip()[:80]
                break
            except OSError:
                pass
    return {"iface": "ccmni0", "operstate": operstate, "carrier": carrier, "md_state": md_state, "rssi_dbm": None}


class RssiTracker:
    """Stateful 1 Hz RSSI filter with Noobia <-55 dBm guard and 10 dBm shift hysteresis."""

    def __init__(self, *, delta_dbm: int = RSSI_DELTA_DBM, cooldown_s: float = RSSI_COOLDOWN_S,
                 home_ssid: str = HOME_SSID, home_low_dbm: int = HOME_LOW_DBM,
                 home_recover_dbm: int = HOME_RECOVER_DBM):
        self.delta_dbm = delta_dbm
        self.cooldown_s = cooldown_s
        self.home_ssid = home_ssid
        self.home_low_dbm = home_low_dbm
        self.home_recover_dbm = home_recover_dbm
        self._last_wifi_rssi: int | None = None
        self._last_wifi_connected: bool | None = None
        self._last_wifi_freq: int | None = None
        self._last_wifi_emit_ts: float = 0.0
        self._home_low_alerted: bool = False
        self._last_bt_rssi: dict[str, int] = {}
        self._last_bt_emit_ts: float = 0.0
        self._last_cell_state: str | None = None

    def check(self, wifi: dict[str, Any], bt: dict[str, Any],
              cell: dict[str, Any], now: float) -> list[tuple[str, dict[str, Any], str]]:
        events: list[tuple[str, dict[str, Any], str]] = []
        iface = wifi.get("iface", WIFI_IFACE)
        connected = bool(wifi.get("connected"))
        rssi = wifi.get("rssi_dbm")
        freq = wifi.get("freq_mhz")
        ssid = wifi.get("ssid")

        # 1. Lynx's explicit rule: alert when Noobia drops below -55 dBm (hysteresis recovers at >= -51 dBm)
        if connected and ssid == self.home_ssid and rssi is not None:
            if rssi < self.home_low_dbm and not self._home_low_alerted:
                self._home_low_alerted = True
                self._last_wifi_rssi = rssi
                self._last_wifi_emit_ts = now
                events.append((
                    "rssi.change",
                    {"iface": iface, "ssid": ssid, "rssi": rssi, "threshold": self.home_low_dbm},
                    f"{ssid} Wi-Fi signal dropped below {self.home_low_dbm} dBm (now {rssi} dBm).",
                ))
            elif rssi >= self.home_recover_dbm and self._home_low_alerted:
                self._home_low_alerted = False

        # 2. General Wi-Fi link transitions & >= 10 dBm shifts
        if self._last_wifi_connected is None:
            self._last_wifi_connected = connected
            self._last_wifi_rssi = rssi
            self._last_wifi_freq = freq
        elif connected != self._last_wifi_connected:
            self._last_wifi_connected = connected
            self._last_wifi_rssi = rssi
            self._last_wifi_freq = freq
            self._last_wifi_emit_ts = now
            state_str = f"reconnected at {rssi} dBm" if connected and rssi is not None else (
                "reconnected" if connected else "disconnected"
            )
            events.append((
                "rssi.change",
                {"iface": iface, "rssi": rssi if rssi is not None else "none", "state": "up" if connected else "down"},
                f"Wi-Fi interface {iface} {state_str}.",
            ))
        elif connected and rssi is not None and not events:
            if self._last_wifi_rssi is None:
                self._last_wifi_rssi = rssi
                self._last_wifi_freq = freq
            else:
                delta = rssi - self._last_wifi_rssi
                band_changed = (freq is not None and self._last_wifi_freq is not None and freq != self._last_wifi_freq)
                if (abs(delta) >= self.delta_dbm or band_changed) and (now - self._last_wifi_emit_ts >= self.cooldown_s):
                    self._last_wifi_rssi = rssi
                    self._last_wifi_freq = freq
                    self._last_wifi_emit_ts = now
                    sign = "+" if delta > 0 else ""
                    extra = f" on {freq} MHz" if freq else ""
                    events.append((
                        "rssi.change",
                        {"iface": iface, "rssi": rssi, "delta": delta, "freq": freq},
                        f"Wi-Fi signal on {iface} shifted to {rssi} dBm ({sign}{delta} dBm){extra}.",
                    ))

        # 3. Bluetooth / BLE connected devices RSSI
        for dev in bt.get("devices") or []:
            mac = dev.get("mac")
            drssi = dev.get("rssi_dbm")
            if not mac or drssi is None:
                continue
            prev = self._last_bt_rssi.get(mac)
            if prev is None:
                self._last_bt_rssi[mac] = drssi
            elif abs(drssi - prev) >= self.delta_dbm and (now - self._last_bt_emit_ts >= self.cooldown_s):
                delta = drssi - prev
                self._last_bt_rssi[mac] = drssi
                self._last_bt_emit_ts = now
                sign = "+" if delta > 0 else ""
                name = dev.get("name") or mac
                events.append((
                    "rssi.change",
                    {"iface": "hci0", "device": name, "rssi": drssi, "delta": delta},
                    f"Bluetooth signal for {name} shifted to {drssi} dBm ({sign}{delta} dBm).",
                ))

        # 4. Cellular / 5G operstate transitions
        cstate = str(cell.get("operstate") or "absent")
        if self._last_cell_state is None:
            self._last_cell_state = cstate
        elif cstate != self._last_cell_state:
            prev_c = self._last_cell_state
            self._last_cell_state = cstate
            events.append((
                "rssi.change",
                {"iface": "ccmni0", "state": cstate, "prev": prev_c},
                f"5G/cellular interface ccmni0 changed from {prev_c} to {cstate}.",
            ))

        return events


def write_snapshot(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def run_once(snapshot_path: Path = SNAPSHOT_PATH) -> dict[str, Any]:
    snap = {
        "updated_at": round(time.time(), 2),
        "wifi": read_wifi_rssi(),
        "bluetooth": read_bt_rssi(),
        "cellular_5g": read_cellular_rssi(),
    }
    write_snapshot(snapshot_path, snap)
    return snap


def run_loop(snapshot_path: Path = SNAPSHOT_PATH) -> None:
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    tracker = RssiTracker()
    last_snap_write = 0.0
    bt_cached: dict[str, Any] = {"present": False, "adapters": [], "devices": []}

    while _RUNNING:
        tick_start = time.monotonic()
        now = time.time()
        wifi = read_wifi_rssi()
        if int(tick_start) % 2 == 0:
            bt_cached = read_bt_rssi()
        cell = read_cellular_rssi()

        for ev, fields, text in tracker.check(wifi, bt_cached, cell, now):
            emit_sense(1, "radio", ev, fields, text)

        if (tick_start - last_snap_write) >= 2.0 or last_snap_write == 0.0:
            last_snap_write = tick_start
            try:
                write_snapshot(snapshot_path, {
                    "updated_at": round(now, 2),
                    "wifi": wifi,
                    "bluetooth": bt_cached,
                    "cellular_5g": cell,
                })
            except OSError:
                pass

        elapsed = time.monotonic() - tick_start
        time.sleep(max(0.05, RSSI_INTERVAL_S - elapsed))


def main() -> int:
    ap = argparse.ArgumentParser(description="Lynx 1 Hz RSSI monitor service")
    ap.add_argument("--once", action="store_true", help="Take one RSSI snapshot, print JSON, and exit")
    ap.add_argument("--snapshot", default=str(SNAPSHOT_PATH))
    args = ap.parse_args()
    if args.once:
        print(json.dumps(run_once(Path(args.snapshot)), indent=2))
        return 0
    run_loop(Path(args.snapshot))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
