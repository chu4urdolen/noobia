#!/usr/bin/env python3
"""Lynx background Spectrum Analyzer + 1 Hz RSSI monitor (lynx-spectrum).

Runs two coordinated loops in one lightweight process:
1. 1 Hz RSSI Monitor (every 1.0 s):
   - Wi-Fi (wlan0): reads /proc/net/wireless and `iw dev wlan0 link` (fast, <5 ms).
   - Bluetooth / BLE (hci*): checks /sys/class/bluetooth/hci*; if an adapter is UP,
     passively reads connected/seen RSSI without stalling the 1 Hz tick.
   - Cellular / 5G (ccmni0 + MD1 CCCI state): passive sysfs check (no intrusive AT probes).
   Emits `NOOBIA P5 radio rssi.change` via syslog (LOG_USER/LOG_NOTICE, ident=noobia-sense)
   only on meaningful shifts (|delta| >= 6 dBm with >= 15 s cooldown, or link state change).

2. Background Spectrum Analyzer (every 25 s):
   - Passive Wi-Fi scan (`iw dev wlan0 scan`, fallback `scan dump`) across 2.4 GHz & 5 GHz.
   - Aggregates per-channel AP counts, strongest APs, band totals, and newly appeared or
     departed strong APs (>= -75 dBm), plus passive 5G/cellular modem readiness state.
   - Writes atomic JSON snapshot to /run/lynx/spectrum.json (mode 0644).
   - Emits `NOOBIA P5 spectrum channel.change` only on notable radio-background changes
     (new/departed strong APs, dominant channel shift, or AP count delta >= 3, >= 30 s cooldown).
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import syslog
import time
from typing import Any

SNAPSHOT_PATH = Path(os.environ.get("LYNX_SPECTRUM_SNAPSHOT", "/run/lynx/spectrum.json"))
WIFI_IFACE = os.environ.get("LYNX_WIFI_IFACE", "wlan0")
RSSI_INTERVAL_S = float(os.environ.get("LYNX_RSSI_INTERVAL_S", "1.0"))
SPECTRUM_INTERVAL_S = float(os.environ.get("LYNX_SPECTRUM_INTERVAL_S", "30.0"))
RSSI_DELTA_DBM = int(os.environ.get("LYNX_RSSI_DELTA_DBM", "10"))
RSSI_COOLDOWN_S = float(os.environ.get("LYNX_RSSI_COOLDOWN_S", "60.0"))
SPECTRUM_COOLDOWN_S = float(os.environ.get("LYNX_SPECTRUM_COOLDOWN_S", "180.0"))
STRONG_AP_ENTER_DBM = -65
STRONG_AP_EXIT_DBM = -78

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
    """Convert Wi-Fi center frequency (MHz) to (band, channel)."""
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
    """Parse RSSI in dBm from /proc/net/wireless."""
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
    """Parse `iw dev wlan0 link` output."""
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


def parse_iw_scan(text: str) -> list[dict[str, Any]]:
    """Parse `iw dev wlan0 scan` or `scan dump` output into AP records."""
    aps: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    for line in text.splitlines():
        m_bss = re.match(r"^BSS\s+([0-9a-fA-F:]{17})", line)
        if m_bss:
            if cur and cur.get("freq_mhz"):
                aps.append(cur)
            cur = {"bssid": m_bss.group(1).lower(), "ssid": "", "freq_mhz": None, "rssi_dbm": None}
            continue
        if cur is None:
            continue
        s = line.strip()
        if s.startswith("freq:"):
            try:
                freq = int(float(s.split(":", 1)[1].strip()))
                band, ch = freq_to_channel(freq)
                cur["freq_mhz"] = freq
                cur["band"] = band
                cur["channel"] = ch
            except ValueError:
                pass
        elif s.startswith("signal:"):
            m_sig = re.search(r"(-?\d+(?:\.\d+)?)\s*dBm", s)
            if m_sig:
                cur["rssi_dbm"] = int(round(float(m_sig.group(1))))
        elif s.startswith("SSID:"):
            raw_ssid = s.split(":", 1)[1].strip()
            # iw escapes NUL bytes as literal \x00; treat all-NUL/control SSIDs as hidden
            cleaned = re.sub(r"\\x[0-9a-fA-F]{2}", "", raw_ssid).strip()
            cur["ssid"] = cleaned if cleaned else ""
    if cur and cur.get("freq_mhz"):
        aps.append(cur)
    aps.sort(key=lambda a: a.get("rssi_dbm") if a.get("rssi_dbm") is not None else -120, reverse=True)
    return aps


def summarize_spectrum(aps: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize parsed AP list into band/channel congestion and strongest APs."""
    by_band: Counter[str] = Counter()
    by_channel: Counter[str] = Counter()
    strong_aps: dict[str, dict[str, Any]] = {}
    all_ap_map: dict[str, dict[str, Any]] = {}
    for ap in aps:
        band = ap.get("band") or "other"
        ch = ap.get("channel") or 0
        by_band[band] += 1
        by_channel[f"{band}:ch{ch}"] += 1
        rssi = ap.get("rssi_dbm")
        all_ap_map[ap["bssid"]] = {
            "ssid": ap.get("ssid") or "<hidden>",
            "rssi_dbm": rssi,
            "channel": ch,
            "band": band,
        }
        if rssi is not None and rssi >= STRONG_AP_ENTER_DBM:
            strong_aps[ap["bssid"]] = all_ap_map[ap["bssid"]]
    top_channels = [{"channel": k, "aps": v} for k, v in by_channel.most_common(6)]
    dominant_channel = top_channels[0]["channel"] if top_channels else None
    top_aps = [
        {
            "ssid": ap.get("ssid") or "<hidden>",
            "bssid": ap["bssid"],
            "band": ap.get("band"),
            "channel": ap.get("channel"),
            "rssi_dbm": ap.get("rssi_dbm"),
        }
        for ap in aps[:12]
    ]
    return {
        "ap_count": len(aps),
        "bands": dict(by_band),
        "dominant_channel": dominant_channel,
        "top_channels": top_channels,
        "top_aps": top_aps,
        "strong_bssids": sorted(strong_aps.keys()),
        "strong_map": strong_aps,
        "all_map": all_ap_map,
    }


def read_wifi_rssi(iface: str = WIFI_IFACE) -> dict[str, Any]:
    """Fast (<5 ms) 1 Hz Wi-Fi RSSI and link reader."""
    info: dict[str, Any] = {"iface": iface, "connected": False, "rssi_dbm": None}
    try:
        proc = subprocess.run(
            ["iw", "dev", iface, "link"],
            capture_output=True, text=True, timeout=1.5,
        )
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
    """Passive Bluetooth/BLE adapter & connected RSSI check (non-blocking)."""
    bt_root = Path("/sys/class/bluetooth")
    adapters = sorted(p.name for p in bt_root.glob("hci*")) if bt_root.is_dir() else []
    if not adapters:
        return {"present": False, "adapters": [], "devices": []}
    devices: list[dict[str, Any]] = []
    # Check connected devices via bluetoothctl only if present; bounded timeout
    try:
        proc = subprocess.run(
            ["bluetoothctl", "devices", "Connected"],
            capture_output=True, text=True, timeout=1.2,
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                m = re.match(r"^Device\s+([0-9A-Fa-f:]{17})\s*(.*)$", line.strip())
                if not m:
                    continue
                mac, name = m.group(1), m.group(2).strip() or m.group(1)
                rssi = None
                try:
                    info_p = subprocess.run(
                        ["bluetoothctl", "info", mac],
                        capture_output=True, text=True, timeout=1.0,
                    )
                    m_r = re.search(r"RSSI:\s*(?:0x[0-9a-fA-F]+\s*\()?(-?\d+)\)?", info_p.stdout)
                    if m_r:
                        rssi = int(m_r.group(1))
                except (OSError, subprocess.TimeoutExpired):
                    pass
                devices.append({"mac": mac, "name": name, "rssi_dbm": rssi})
    except (OSError, subprocess.TimeoutExpired):
        pass
    return {"present": True, "adapters": adapters, "devices": devices}


def read_cellular_5g_state() -> dict[str, Any]:
    """Passive cellular/5G modem & ccmni0 interface check (no intrusive AT commands)."""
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
    for cand in (
        Path("/sys/kernel/ccci/boot"),
        Path("/sys/devices/platform/1000d000.toprgu/md_state"),
    ):
        if cand.is_file():
            try:
                md_state = cand.read_text(encoding="utf-8", errors="replace").strip()[:80]
                break
            except OSError:
                pass
    return {
        "iface": "ccmni0",
        "operstate": operstate,
        "carrier": carrier,
        "md_state": md_state,
        "rssi_dbm": None,
        "nr_bands_supported": ["n1", "n3", "n5", "n7", "n8", "n20", "n28A", "n38", "n40", "n41", "n66", "n77", "n78"],
    }


def scan_wifi_spectrum(iface: str = WIFI_IFACE) -> list[dict[str, Any]]:
    """Run passive Wi-Fi scan, falling back to `scan dump` if kernel is busy."""
    for cmd in (["iw", "dev", iface, "scan"], ["iw", "dev", iface, "scan", "dump"]):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=8.0)
            if proc.returncode == 0 and proc.stdout.strip():
                aps = parse_iw_scan(proc.stdout)
                if aps:
                    return aps
        except (OSError, subprocess.TimeoutExpired):
            continue
    return []


class RadioTracker:
    """Stateful hysteresis + cooldown filter for 1 Hz RSSI and periodic spectrum diffs."""

    def __init__(self, rssi_delta_dbm: int = RSSI_DELTA_DBM,
                 rssi_cooldown_s: float = RSSI_COOLDOWN_S,
                 spectrum_cooldown_s: float = SPECTRUM_COOLDOWN_S):
        self.rssi_delta_dbm = rssi_delta_dbm
        self.rssi_cooldown_s = rssi_cooldown_s
        self.spectrum_cooldown_s = spectrum_cooldown_s
        self._last_wifi_rssi: int | None = None
        self._last_wifi_connected: bool | None = None
        self._last_wifi_freq: int | None = None
        self._last_wifi_emit_ts: float = 0.0
        self._last_bt_rssi: dict[str, int] = {}
        self._last_bt_emit_ts: float = 0.0
        self._last_cell_state: str | None = None
        self._last_spec: dict[str, Any] | None = None
        self._last_spec_emit_ts: float = 0.0

    def check_rssi(self, wifi: dict[str, Any], bt: dict[str, Any],
                   cell: dict[str, Any], now: float) -> list[tuple[str, dict[str, Any], str]]:
        """Evaluate 1 Hz radio samples; return list of (event, fields, text) to emit."""
        events: list[tuple[str, dict[str, Any], str]] = []
        iface = wifi.get("iface", WIFI_IFACE)
        connected = bool(wifi.get("connected"))
        rssi = wifi.get("rssi_dbm")
        freq = wifi.get("freq_mhz")

        if self._last_wifi_connected is None:
            self._last_wifi_connected = connected
            self._last_wifi_rssi = rssi
            self._last_wifi_freq = freq
        else:
            if connected != self._last_wifi_connected:
                self._last_wifi_connected = connected
                self._last_wifi_rssi = rssi
                self._last_wifi_freq = freq
                self._last_wifi_emit_ts = now
                state_str = f"reconnected at {rssi} dBm" if connected and rssi is not None else (
                    "reconnected" if connected else "disconnected"
                )
                events.append((
                    "rssi.change",
                    {"iface": iface, "rssi": rssi if rssi is not None else "none", "delta": 0, "state": "up" if connected else "down"},
                    f"Wi-Fi interface {iface} {state_str}.",
                ))
            elif connected and rssi is not None:
                if self._last_wifi_rssi is None:
                    self._last_wifi_rssi = rssi
                    self._last_wifi_freq = freq
                else:
                    delta = rssi - self._last_wifi_rssi
                    band_changed = (freq is not None and self._last_wifi_freq is not None and freq != self._last_wifi_freq)
                    if (abs(delta) >= self.rssi_delta_dbm or band_changed) and (now - self._last_wifi_emit_ts >= self.rssi_cooldown_s):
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

        # Bluetooth / BLE connected devices RSSI
        for dev in bt.get("devices") or []:
            mac = dev.get("mac")
            drssi = dev.get("rssi_dbm")
            if not mac or drssi is None:
                continue
            prev = self._last_bt_rssi.get(mac)
            if prev is None:
                self._last_bt_rssi[mac] = drssi
            elif abs(drssi - prev) >= self.rssi_delta_dbm and (now - self._last_bt_emit_ts >= self.rssi_cooldown_s):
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

        # Cellular / 5G operstate transitions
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

    def check_spectrum(self, summary: dict[str, Any], now: float) -> list[tuple[str, dict[str, Any], str]]:
        """Compare new Wi-Fi spectrum summary to previous baseline; emit on notable shifts."""
        if self._last_spec is None:
            self._last_spec = summary
            return []
        prev = self._last_spec
        prev_strong = set(prev.get("strong_bssids") or [])
        cur_strong = set(summary.get("strong_bssids") or [])
        cur_all = summary.get("all_map") or {}
        # Hysteresis: an AP only counts as "departed" if it disappeared or dropped below STRONG_AP_EXIT_DBM
        appeared = sorted(cur_strong - prev_strong)
        departed = sorted(
            b for b in (prev_strong - cur_strong)
            if b not in cur_all or (cur_all[b].get("rssi_dbm") is not None and cur_all[b]["rssi_dbm"] < STRONG_AP_EXIT_DBM)
        )
        ap_delta = summary.get("ap_count", 0) - prev.get("ap_count", 0)
        dom_changed = (
            summary.get("dominant_channel") != prev.get("dominant_channel")
            and summary.get("dominant_channel") is not None
        )

        notable = bool(appeared or departed or abs(ap_delta) >= 6 or dom_changed)
        if not notable or (now - self._last_spec_emit_ts < self.spectrum_cooldown_s):
            return []

        self._last_spec = summary
        self._last_spec_emit_ts = now
        notes: list[str] = []
        strong_map = summary.get("strong_map") or {}
        prev_map = prev.get("strong_map") or {}
        if appeared:
            names = [strong_map.get(b, {}).get("ssid", b) for b in appeared[:3]]
            notes.append(f"new strong APs: {', '.join(names)}")
        if departed:
            names = [prev_map.get(b, {}).get("ssid", b) for b in departed[:3]]
            notes.append(f"strong APs left: {', '.join(names)}")
        if dom_changed:
            notes.append(f"busiest channel is now {summary.get('dominant_channel')}")
        if abs(ap_delta) >= 6:
            sign = "+" if ap_delta > 0 else ""
            notes.append(f"total APs {summary.get('ap_count')} ({sign}{ap_delta})")

        detail = "; ".join(notes)
        text = (
            f"Radio spectrum changed ({summary.get('ap_count')} Wi-Fi APs across "
            f"{summary.get('bands', {}).get('2.4GHz', 0)} on 2.4 GHz, "
            f"{summary.get('bands', {}).get('5GHz', 0)} on 5 GHz): {detail}."
        )
        return [(
            "channel.change",
            {
                "aps": summary.get("ap_count", 0),
                "delta": ap_delta,
                "dominant": summary.get("dominant_channel") or "none",
            },
            text,
        )]


def write_snapshot(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def run_once(snapshot_path: Path = SNAPSHOT_PATH) -> dict[str, Any]:
    now = time.time()
    wifi = read_wifi_rssi()
    bt = read_bt_rssi()
    cell = read_cellular_5g_state()
    aps = scan_wifi_spectrum()
    spec = summarize_spectrum(aps)
    spec_out = {k: v for k, v in spec.items() if k not in ("strong_map", "all_map")}
    snap = {
        "updated_at": round(now, 2),
        "rssi": {"wifi": wifi, "bluetooth": bt, "cellular_5g": cell},
        "spectrum": {"wifi": spec_out, "cellular_5g": cell},
    }
    write_snapshot(snapshot_path, snap)
    return snap


def run_loop(snapshot_path: Path = SNAPSHOT_PATH) -> None:
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    tracker = RadioTracker()
    last_spec_ts = 0.0
    last_snap_write = 0.0
    last_spec_out: dict[str, Any] = {}

    while _RUNNING:
        tick_start = time.monotonic()
        now = time.time()

        wifi = read_wifi_rssi()
        # Check BT/cellular every 2 s to keep CPU near zero while Wi-Fi stays strict 1 Hz
        bt = read_bt_rssi() if int(tick_start) % 2 == 0 else {"present": Path("/sys/class/bluetooth").is_dir() and any(Path("/sys/class/bluetooth").glob("hci*")), "adapters": [], "devices": []}
        cell = read_cellular_5g_state()

        for ev, fields, text in tracker.check_rssi(wifi, bt, cell, now):
            emit_sense(2, "radio", ev, fields, text)

        if (tick_start - last_spec_ts) >= SPECTRUM_INTERVAL_S or last_spec_ts == 0.0:
            last_spec_ts = tick_start
            aps = scan_wifi_spectrum()
            if aps:
                spec = summarize_spectrum(aps)
                last_spec_out = {k: v for k, v in spec.items() if k not in ("strong_map", "all_map")}
                for ev, fields, text in tracker.check_spectrum(spec, now):
                    emit_sense(2, "spectrum", ev, fields, text)

        if (tick_start - last_snap_write) >= 2.0 or last_snap_write == 0.0:
            last_snap_write = tick_start
            try:
                write_snapshot(snapshot_path, {
                    "updated_at": round(now, 2),
                    "rssi": {"wifi": wifi, "bluetooth": bt, "cellular_5g": cell},
                    "spectrum": {"wifi": last_spec_out, "cellular_5g": cell},
                })
            except OSError:
                pass

        elapsed = time.monotonic() - tick_start
        sleep_s = max(0.05, RSSI_INTERVAL_S - elapsed)
        time.sleep(sleep_s)


def main() -> int:
    ap = argparse.ArgumentParser(description="Lynx background spectrum analyzer + 1 Hz RSSI monitor")
    ap.add_argument("--once", action="store_true", help="Take one snapshot, print JSON, and exit")
    ap.add_argument("--snapshot", default=str(SNAPSHOT_PATH), help="Snapshot output path")
    args = ap.parse_args()
    if args.once:
        snap = run_once(Path(args.snapshot))
        print(json.dumps(snap, indent=2))
        return 0
    run_loop(Path(args.snapshot))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
