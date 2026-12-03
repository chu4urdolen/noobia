#!/usr/bin/env python3
"""Lynx Background Spectrum Analyzer Service (lynx-spectrum).

Dedicated background Wi-Fi (2.4 / 5 / 6 GHz) and 5G/cellular spectrum analyzer.
Separated from `lynx-rssi` (1 Hz RSSI monitor) so each service has one clear job.

Parses rich RF telemetry from `iw dev wlan0 scan` (fallback `scan dump`):
- SSID (sanitized; NUL-escaped SSIDs become `<hidden>`), BSSID, band, channel, dBm
- Channel width (20/40/80/160 MHz), Wi-Fi generation (Wi-Fi 4/5/6), security (Open/WPA2/WPA3)
- BSS Load: station count and channel utilization % (airtime busy)
- Passive 5G/LTE modem band readiness state

Emits `NOOBIA P2 spectrum channel.change` via syslog (LOG_USER/LOG_NOTICE, ident=noobia-sense)
STRICTLY matching Lynx's own requested triggers (2026-12-02):
1. New or gone SSID (2-scan confirmation for "gone" to avoid missed-beacon flaps)
2. Unknown BSSID appears (compared against persistent known_bssids.json)
3. Any beacon jumps > 10 dBm between consecutive scans
4. 5 GHz band suddenly gets crowded (>= 6 APs, +3 jump, or 5 GHz BSS utilization >= 40%)
No raw RSSI history or small AP-count chatter.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import syslog
import time
from typing import Any

SNAPSHOT_PATH = Path(os.environ.get("LYNX_SPECTRUM_SNAPSHOT", "/run/lynx/spectrum.json"))
KNOWN_BSSIDS_PATH = Path(os.environ.get("LYNX_KNOWN_BSSIDS", "/var/lib/noobia/radio/known_bssids.json"))
HISTORY_DB_PATH = Path(os.environ.get("LYNX_SPECTRUM_HISTORY_DB", "/var/lib/noobia/radio/spectrum_history.db"))
HISTORY_RETENTION_H = float(os.environ.get("LYNX_SPECTRUM_HISTORY_HOURS", "48"))
WIND_CHIME_FLAG = Path(os.environ.get("LYNX_WIND_CHIME_ENABLED", "/var/lib/noobia/radio/wind_chime_enabled"))
WIND_CHIME_ABSENCE_S = float(os.environ.get("LYNX_WIND_CHIME_ABSENCE_S", "180.0"))
MUSIC_BOX_TOOL = Path(os.environ.get("LYNX_MUSIC_BOX_TOOL", "/var/lib/noobia/tools/music_box.py"))
DISPLAY_POSE_BIN = Path(os.environ.get("LYNX_DISPLAY_POSE_BIN", "/usr/local/share/noobia/agent-tools/lynx_display_pose.sh"))
POWER_MODE_PATH = Path(os.environ.get("LYNX_POWER_MODE", "/var/lib/noobia/power-mode"))
WIFI_IFACE = os.environ.get("LYNX_WIFI_IFACE", "wlan0")
SPECTRUM_INTERVAL_S = float(os.environ.get("LYNX_SPECTRUM_INTERVAL_S", "30.0"))
SPECTRUM_COOLDOWN_S = float(os.environ.get("LYNX_SPECTRUM_COOLDOWN_S", "90.0"))
BEACON_JUMP_DBM = int(os.environ.get("LYNX_BEACON_JUMP_DBM", "10"))
FIVEG_CROWD_APS = int(os.environ.get("LYNX_5G_CROWD_APS", "6"))
FIVEG_CROWD_JUMP = int(os.environ.get("LYNX_5G_CROWD_JUMP", "3"))
FIVEG_CROWD_UTIL_PCT = float(os.environ.get("LYNX_5G_CROWD_UTIL_PCT", "40.0"))

_RUNNING = True


def _handle_signal(_signum: int, _frame: Any) -> None:
    global _RUNNING
    _RUNNING = False


def emit_sense(priority: int, sense_name: str, event: str,
               fields: dict[str, Any], text: str) -> None:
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


def parse_iw_scan(text: str) -> list[dict[str, Any]]:
    """Parse rich AP telemetry (width, Wi-Fi gen, security, BSS Load) from `iw scan`."""
    aps: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    section = ""
    for line in text.splitlines():
        m_bss = re.match(r"^BSS\s+([0-9a-fA-F:]{17})", line)
        if m_bss:
            if cur and cur.get("freq_mhz"):
                aps.append(cur)
            cur = {
                "bssid": m_bss.group(1).lower(),
                "ssid": "",
                "freq_mhz": None,
                "band": None,
                "channel": None,
                "rssi_dbm": None,
                "width_mhz": 20,
                "wifi_gen": "legacy",
                "security": "Open",
                "station_count": None,
                "channel_util_pct": None,
            }
            section = ""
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
            cleaned = re.sub(r"\\x[0-9a-fA-F]{2}", "", raw_ssid).strip()
            cur["ssid"] = cleaned
        elif s.startswith("capability:") and "Privacy" in s and cur["security"] == "Open":
            cur["security"] = "WEP/Private"
        elif s.startswith("RSN:"):
            section = "RSN"
            if cur["security"] in ("Open", "WEP/Private"):
                cur["security"] = "WPA2"
        elif s.startswith("WPA:"):
            section = "WPA"
            if cur["security"] in ("Open", "WEP/Private"):
                cur["security"] = "WPA"
        elif s.startswith("HT capabilities:") or s.startswith("HT operation:"):
            section = "HT"
            if cur["wifi_gen"] == "legacy":
                cur["wifi_gen"] = "Wi-Fi 4"
        elif s.startswith("VHT capabilities:") or s.startswith("VHT operation:"):
            section = "VHT"
            if cur["wifi_gen"] in ("legacy", "Wi-Fi 4"):
                cur["wifi_gen"] = "Wi-Fi 5"
        elif s.startswith("HE capabilities:") or s.startswith("HE operation:"):
            section = "HE"
            cur["wifi_gen"] = "Wi-Fi 6"
        elif s.startswith("BSS Load:"):
            section = "BSS_LOAD"
        elif section == "RSN" and "Authentication suites:" in s:
            if "SAE" in s:
                cur["security"] = "WPA3-SAE"
            elif "PSK" in s:
                cur["security"] = "WPA2-PSK"
            elif "802.1X" in s:
                cur["security"] = "WPA2-Enterprise"
        elif section == "HT" and "STA channel width:" in s:
            if "any" in s or "40" in s:
                cur["width_mhz"] = max(cur["width_mhz"], 40)
        elif section == "VHT" and "channel width:" in s:
            if "80 MHz" in s or "(1)" in s:
                cur["width_mhz"] = max(cur["width_mhz"], 80)
            elif "160" in s or "(2)" in s:
                cur["width_mhz"] = max(cur["width_mhz"], 160)
        elif section == "BSS_LOAD":
            m_sta = re.search(r"station count:\s*(\d+)", s)
            if m_sta:
                cur["station_count"] = int(m_sta.group(1))
            m_util = re.search(r"channel utilisation:\s*(\d+)/255", s)
            if m_util:
                cur["channel_util_pct"] = round(int(m_util.group(1)) * 100.0 / 255.0, 1)
    if cur and cur.get("freq_mhz"):
        aps.append(cur)
    aps.sort(key=lambda a: a.get("rssi_dbm") if a.get("rssi_dbm") is not None else -120, reverse=True)
    return aps


def summarize_spectrum(aps: list[dict[str, Any]]) -> dict[str, Any]:
    by_band: Counter[str] = Counter()
    by_channel: Counter[str] = Counter()
    util_by_band: dict[str, list[float]] = {"2.4GHz": [], "5GHz": [], "6GHz": []}
    for ap in aps:
        band = ap.get("band") or "other"
        ch = ap.get("channel") or 0
        by_band[band] += 1
        by_channel[f"{band}:ch{ch}"] += 1
        u = ap.get("channel_util_pct")
        if u is not None and band in util_by_band:
            util_by_band[band].append(u)
    top_channels = [{"channel": k, "aps": v} for k, v in by_channel.most_common(6)]
    dominant_channel = top_channels[0]["channel"] if top_channels else None
    max_5g_util = max(util_by_band["5GHz"]) if util_by_band["5GHz"] else None
    max_24g_util = max(util_by_band["2.4GHz"]) if util_by_band["2.4GHz"] else None
    fiveg_count = by_band.get("5GHz", 0)
    fiveg_crowded = bool(
        fiveg_count >= FIVEG_CROWD_APS
        or (max_5g_util is not None and max_5g_util >= FIVEG_CROWD_UTIL_PCT)
    )
    return {
        "ap_count": len(aps),
        "bands": dict(by_band),
        "dominant_channel": dominant_channel,
        "top_channels": top_channels,
        "max_24g_util_pct": max_24g_util,
        "max_5g_util_pct": max_5g_util,
        "fiveg_crowded": fiveg_crowded,
        "top_aps": [
            {
                "ssid": ap.get("ssid") or "<hidden>",
                "bssid": ap["bssid"],
                "band": ap.get("band"),
                "channel": ap.get("channel"),
                "width_mhz": ap.get("width_mhz"),
                "wifi_gen": ap.get("wifi_gen"),
                "security": ap.get("security"),
                "rssi_dbm": ap.get("rssi_dbm"),
                "station_count": ap.get("station_count"),
                "channel_util_pct": ap.get("channel_util_pct"),
            }
            for ap in aps[:15]
        ],
    }


def read_cellular_5g_summary() -> dict[str, Any]:
    operstate = "absent"
    p_op = Path("/sys/class/net/ccmni0/operstate")
    if p_op.is_file():
        try:
            operstate = p_op.read_text(encoding="utf-8", errors="replace").strip()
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
    return {
        "iface": "ccmni0",
        "operstate": operstate,
        "md_state": md_state,
        "nr_bands_supported": ["n1", "n3", "n5", "n7", "n8", "n20", "n28A", "n38", "n40", "n41", "n66", "n77", "n78"],
    }


def scan_wifi_spectrum(iface: str = WIFI_IFACE) -> list[dict[str, Any]]:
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


class SpectrumTracker:
    """Tracks Lynx's exact 4 spectrum triggers with anti-flap confirmation."""

    def __init__(self, *, known_bssids: set[str] | None = None,
                 cooldown_s: float = SPECTRUM_COOLDOWN_S,
                 beacon_jump_dbm: int = BEACON_JUMP_DBM):
        self.known_bssids: set[str] = set(known_bssids) if known_bssids else set()
        self._seeded_known: bool = bool(known_bssids)
        self.cooldown_s = cooldown_s
        self.beacon_jump_dbm = beacon_jump_dbm
        self._prev_ssids: set[str] | None = None
        self._missing_ssid_strikes: dict[str, int] = {}
        self._prev_rssi_by_bssid: dict[str, tuple[str, int]] = {}
        self._prev_5g_count: int | None = None
        self._was_5g_crowded: bool = False
        self._last_emit_ts: float = 0.0

    def evaluate(self, aps: list[dict[str, Any]], summary: dict[str, Any],
                 now: float) -> list[tuple[str, dict[str, Any], str]]:
        cur_ssids = {ap["ssid"] for ap in aps if ap.get("ssid")}
        cur_bssids = {ap["bssid"] for ap in aps}
        cur_rssi = {
            ap["bssid"]: (ap.get("ssid") or "<hidden>", ap["rssi_dbm"])
            for ap in aps if ap.get("rssi_dbm") is not None
        }
        cur_5g = (summary.get("bands") or {}).get("5GHz", 0)
        cur_5g_crowded = bool(summary.get("fiveg_crowded"))

        # First scan seeds baseline silently
        if self._prev_ssids is None:
            self._prev_ssids = set(cur_ssids)
            if not self._seeded_known:
                self.known_bssids.update(cur_bssids)
                self._seeded_known = True
            self._prev_rssi_by_bssid = dict(cur_rssi)
            self._prev_5g_count = cur_5g
            self._was_5g_crowded = cur_5g_crowded
            return []

        notes: list[str] = []

        # 1. New or gone SSID (2-scan confirmation for "gone")
        new_ssids = sorted(cur_ssids - self._prev_ssids)
        for s in cur_ssids:
            self._missing_ssid_strikes.pop(s, None)
        gone_confirmed: list[str] = []
        for s in sorted(self._prev_ssids - cur_ssids):
            strikes = self._missing_ssid_strikes.get(s, 0) + 1
            if strikes >= 2:
                gone_confirmed.append(s)
                self._missing_ssid_strikes.pop(s, None)
            else:
                self._missing_ssid_strikes[s] = strikes
        self._prev_ssids = (self._prev_ssids | cur_ssids) - set(gone_confirmed)

        if new_ssids:
            notes.append(f"new SSID: {', '.join(new_ssids[:3])}")
        if gone_confirmed:
            notes.append(f"gone SSID: {', '.join(gone_confirmed[:3])}")

        # 2. Unknown BSSID appears
        unknown_bssids = sorted(cur_bssids - self.known_bssids)
        if unknown_bssids:
            bssid_labels = []
            for b in unknown_bssids[:3]:
                lbl = cur_rssi.get(b, ("<hidden>", None))[0]
                bssid_labels.append(f"{lbl} ({b})")
            notes.append(f"unknown BSSID: {', '.join(bssid_labels)}")
            self.known_bssids.update(unknown_bssids)

        # 3. Any beacon jumps > 10 dBm
        jumps: list[str] = []
        for b, (lbl, rssi) in cur_rssi.items():
            prev_entry = self._prev_rssi_by_bssid.get(b)
            if prev_entry is not None:
                delta = rssi - prev_entry[1]
                if abs(delta) > self.beacon_jump_dbm:
                    sign = "+" if delta > 0 else ""
                    jumps.append(f"{lbl} {sign}{delta} dBm (now {rssi} dBm)")
        self._prev_rssi_by_bssid.update(cur_rssi)
        if jumps:
            notes.append(f"beacon jump: {'; '.join(jumps[:2])}")

        # 4. 5 GHz band suddenly gets crowded
        fiveg_jump = (cur_5g - self._prev_5g_count) if self._prev_5g_count is not None else 0
        if (cur_5g_crowded and not self._was_5g_crowded) or fiveg_jump >= FIVEG_CROWD_JUMP:
            util_s = f", max util {summary.get('max_5g_util_pct')}%" if summary.get("max_5g_util_pct") is not None else ""
            notes.append(f"5 GHz crowded ({cur_5g} APs{util_s})")
        self._prev_5g_count = cur_5g
        self._was_5g_crowded = cur_5g_crowded

        if not notes or (now - self._last_emit_ts < self.cooldown_s):
            return []

        self._last_emit_ts = now
        text = f"Spectrum alert: {'; '.join(notes)}."
        return [(
            "channel.change",
            {
                "aps": summary.get("ap_count", 0),
                "fiveg": cur_5g,
                "dominant": summary.get("dominant_channel") or "none",
            },
            text,
        )]


def _load_known_bssids(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return {str(x).lower() for x in data if isinstance(x, str)}
    except (OSError, ValueError):
        pass
    return set()


def _save_known_bssids(path: Path, bssids: set[str]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(sorted(bssids)[-500:], indent=2) + "\n", encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except OSError:
        pass


class SpectrumHistory:
    """Bounded SQLite history log of Wi-Fi neighbor sightings and appeared/gone transitions."""

    def __init__(self, db_path: Path = HISTORY_DB_PATH, retention_hours: float = HISTORY_RETENTION_H):
        self.db_path = Path(db_path)
        self.retention_s = max(3600.0, float(retention_hours) * 3600.0)
        self._present: dict[str, dict[str, Any]] = {}
        self._last_gone_at: dict[str, float] = {}
        self._last_chime_at: dict[str, float] = {}
        self._seeded = False
        self._last_prune = 0.0
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.execute(
                """CREATE TABLE IF NOT EXISTS neighbors (
                    bssid TEXT PRIMARY KEY,
                    ssid TEXT NOT NULL,
                    band TEXT,
                    channel INTEGER,
                    first_seen REAL NOT NULL,
                    last_seen REAL NOT NULL,
                    sightings INTEGER NOT NULL DEFAULT 1,
                    min_rssi INTEGER,
                    max_rssi INTEGER,
                    last_rssi INTEGER,
                    transitions INTEGER NOT NULL DEFAULT 0,
                    song TEXT
                )"""
            )
            cols = {r[1] for r in con.execute("PRAGMA table_info(neighbors)").fetchall()}
            if "song" not in cols:
                con.execute("ALTER TABLE neighbors ADD COLUMN song TEXT")
            con.execute(
                """CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    kind TEXT NOT NULL,
                    ssid TEXT NOT NULL,
                    bssid TEXT NOT NULL,
                    band TEXT,
                    channel INTEGER,
                    rssi_dbm INTEGER
                )"""
            )
            con.execute("CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts)")

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self.db_path), timeout=5.0)
        con.execute("PRAGMA journal_mode=WAL")
        return con

    def record_scan(self, aps: list[dict[str, Any]], now: float | None = None) -> None:
        ts = float(now if now is not None else time.time())
        cur: dict[str, dict[str, Any]] = {}
        for ap in aps:
            bssid = str(ap.get("bssid") or "").lower()
            if not bssid:
                continue
            cur[bssid] = {
                "ssid": str(ap.get("ssid") or "<hidden>"),
                "band": ap.get("band"),
                "channel": ap.get("channel"),
                "rssi_dbm": ap.get("rssi_dbm"),
            }

        appeared = [b for b in cur if b not in self._present] if self._seeded else []
        gone = [b for b in self._present if b not in cur] if self._seeded else []

        with self._connect() as con:
            for bssid, info in cur.items():
                rssi = info["rssi_dbm"]
                is_new = 1 if bssid in appeared else 0
                con.execute(
                    """INSERT INTO neighbors
                       (bssid, ssid, band, channel, first_seen, last_seen, sightings, min_rssi, max_rssi, last_rssi, transitions)
                       VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
                       ON CONFLICT(bssid) DO UPDATE SET
                           ssid = CASE WHEN excluded.ssid != '<hidden>' THEN excluded.ssid ELSE neighbors.ssid END,
                           band = COALESCE(excluded.band, neighbors.band),
                           channel = COALESCE(excluded.channel, neighbors.channel),
                           last_seen = excluded.last_seen,
                           sightings = neighbors.sightings + 1,
                           min_rssi = CASE
                               WHEN neighbors.min_rssi IS NULL THEN excluded.min_rssi
                               WHEN excluded.min_rssi IS NULL THEN neighbors.min_rssi
                               WHEN excluded.min_rssi < neighbors.min_rssi THEN excluded.min_rssi
                               ELSE neighbors.min_rssi END,
                           max_rssi = CASE
                               WHEN neighbors.max_rssi IS NULL THEN excluded.max_rssi
                               WHEN excluded.max_rssi IS NULL THEN neighbors.max_rssi
                               WHEN excluded.max_rssi > neighbors.max_rssi THEN excluded.max_rssi
                               ELSE neighbors.max_rssi END,
                           last_rssi = COALESCE(excluded.last_rssi, neighbors.last_rssi),
                           transitions = neighbors.transitions + ?""",
                    (bssid, info["ssid"], info["band"], info["channel"], ts, ts, rssi, rssi, rssi, is_new, is_new),
                )
            for bssid in appeared:
                info = cur[bssid]
                con.execute(
                    "INSERT INTO events (ts, kind, ssid, bssid, band, channel, rssi_dbm) VALUES (?, 'appeared', ?, ?, ?, ?, ?)",
                    (ts, info["ssid"], bssid, info["band"], info["channel"], info["rssi_dbm"]),
                )
            chime_item: tuple[str, str, str] | None = None  # (ssid, instrument, pattern)
            if appeared:
                for bssid in appeared:
                    gone_at = self._last_gone_at.get(bssid)
                    last_chime = self._last_chime_at.get(bssid, 0.0)
                    # Tweak 2: only ring if genuinely new or absent for >= WIND_CHIME_ABSENCE_S
                    if gone_at is not None and (ts - gone_at) < WIND_CHIME_ABSENCE_S:
                        continue
                    if ts - last_chime < WIND_CHIME_ABSENCE_S:
                        continue
                    row = con.execute("SELECT song FROM neighbors WHERE bssid = ?", (bssid,)).fetchone()
                    if row and row[0] and str(row[0]).strip():
                        inst, pat = _parse_song_spec(str(row[0]).strip())
                        chime_item = (cur[bssid]["ssid"], inst, pat)
                        self._last_chime_at[bssid] = ts
                        break
            for bssid in gone:
                self._last_gone_at[bssid] = ts
                info = self._present[bssid]
                con.execute(
                    "INSERT INTO events (ts, kind, ssid, bssid, band, channel, rssi_dbm) VALUES (?, 'gone', ?, ?, ?, ?, ?)",
                    (ts, info["ssid"], bssid, info["band"], info["channel"], info["rssi_dbm"]),
                )
                con.execute("UPDATE neighbors SET transitions = transitions + 1 WHERE bssid = ?", (bssid,))
            if ts - self._last_prune >= 600.0:
                con.execute("DELETE FROM events WHERE ts < ?", (ts - self.retention_s,))
                con.execute("DELETE FROM neighbors WHERE last_seen < ?", (ts - max(self.retention_s, 7 * 86400.0),))
                self._last_prune = ts

        self._present = cur
        self._seeded = True
        if chime_item:
            ssid_name, inst, pat = chime_item
            _play_wind_chime(ssid_name, pat, inst)


def _parse_song_spec(raw: str) -> tuple[str, str]:
    """Parse optional 'pluck:0 4 7' or 'chime:0 4 7' prefix; default instrument is 'chime'."""
    if ":" in raw:
        head, tail = raw.split(":", 1)
        h = head.strip().lower()
        if h in ("chime", "pluck", "warm", "bell", "sine"):
            return h, tail.strip()
    return "chime", raw.strip()


def _wind_chime_enabled() -> bool:
    try:
        if POWER_MODE_PATH.is_file() and POWER_MODE_PATH.read_text(encoding="utf-8").strip().lower() in ("power-saving", "powersave", "sleep"):
            return False
    except OSError:
        pass
    try:
        if WIND_CHIME_FLAG.is_file():
            return WIND_CHIME_FLAG.read_text(encoding="utf-8").strip().lower() not in ("0", "false", "off", "no")
    except OSError:
        pass
    return True


def _set_chime_pose(pose: str = "03_look_left") -> None:
    if not DISPLAY_POSE_BIN.is_file():
        return
    try:
        subprocess.Popen(
            [str(DISPLAY_POSE_BIN)],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).communicate(input=json.dumps({"pose": pose}).encode("utf-8"), timeout=3)
    except Exception:
        pass


def _play_wind_chime(ssid: str, pattern: str, instrument: str = "chime") -> None:
    if not pattern or not _wind_chime_enabled() or not MUSIC_BOX_TOOL.is_file():
        return
    # Tweak 4: small "who is playing right now" line in the senses log
    safe_ssid = re.sub(r"[^A-Za-z0-9_.-]+", "_", ssid or "neighbor")[:32]
    emit_sense(
        1, "spectrum", "wind_chime",
        {"ssid": safe_ssid, "instrument": instrument},
        f"Wind chime playing ({instrument}) for {ssid}.",
    )
    # Tweak 6: visual pose change so her face matches the sound
    _set_chime_pose("03_look_left" if instrument == "pluck" else "02_talking")
    payload = json.dumps({"action": "play", "pattern": pattern, "instrument": instrument, "period": 0.35})
    try:
        subprocess.Popen(
            ["/usr/bin/python3", str(MUSIC_BOX_TOOL)],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).communicate(input=payload.encode("utf-8"), timeout=12)
    except Exception:
        pass


def write_snapshot(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def run_once(snapshot_path: Path = SNAPSHOT_PATH) -> dict[str, Any]:
    aps = scan_wifi_spectrum()
    spec = summarize_spectrum(aps)
    snap = {
        "updated_at": round(time.time(), 2),
        "wifi": spec,
        "cellular_5g": read_cellular_5g_summary(),
    }
    write_snapshot(snapshot_path, snap)
    return snap


def run_loop(snapshot_path: Path = SNAPSHOT_PATH,
             known_path: Path = KNOWN_BSSIDS_PATH,
             history_path: Path = HISTORY_DB_PATH) -> None:
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    known = _load_known_bssids(known_path)
    tracker = SpectrumTracker(known_bssids=known)
    history: SpectrumHistory | None = None
    try:
        history = SpectrumHistory(history_path)
    except (OSError, sqlite3.Error):
        history = None

    while _RUNNING:
        tick_start = time.monotonic()
        now = time.time()
        aps = scan_wifi_spectrum()
        if aps:
            spec = summarize_spectrum(aps)
            if history is not None:
                try:
                    history.record_scan(aps, now)
                except (OSError, sqlite3.Error):
                    pass
            prev_known_count = len(tracker.known_bssids)
            for ev, fields, text in tracker.evaluate(aps, spec, now):
                emit_sense(1, "spectrum", ev, fields, text)
            if len(tracker.known_bssids) != prev_known_count or not known_path.is_file():
                _save_known_bssids(known_path, tracker.known_bssids)
            try:
                write_snapshot(snapshot_path, {
                    "updated_at": round(now, 2),
                    "wifi": spec,
                    "cellular_5g": read_cellular_5g_summary(),
                })
            except OSError:
                pass
        elapsed = time.monotonic() - tick_start
        time.sleep(max(1.0, SPECTRUM_INTERVAL_S - elapsed))


def main() -> int:
    ap = argparse.ArgumentParser(description="Lynx background spectrum analyzer service")
    ap.add_argument("--once", action="store_true", help="Take one spectrum snapshot, print JSON, and exit")
    ap.add_argument("--snapshot", default=str(SNAPSHOT_PATH))
    args = ap.parse_args()
    if args.once:
        print(json.dumps(run_once(Path(args.snapshot)), indent=2))
        return 0
    run_loop(Path(args.snapshot))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
