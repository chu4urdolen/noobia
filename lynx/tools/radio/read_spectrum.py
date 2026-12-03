#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Read Lynx's Wi-Fi/5G spectrum analyzer and Radio Wind-Chime: action='snapshot' (default) returns the live scan; action='history' queries the 48-hour neighbor history log (including each neighbor's assigned wind-chime song); action='set_song' assigns a short music_box note pattern (e.g. '0 4 7') and instrument ('chime' or 'pluck') to a neighbor SSID so it plays like a wind chime whenever that neighbor is new or returns after being away; action='toggle_chime' turns the wind-chime reflex on or off.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["snapshot","history","set_song","toggle_chime"],"description":"'snapshot' (default), 'history', 'set_song', or 'toggle_chime'."},"hours":{"type":"number","description":"For action='history': lookback window in hours (default 6, max 48)."},"ssid":{"type":"string","description":"For action='history' (optional filter) or action='set_song' (target neighbor SSID or BSSID)."},"song":{"type":"string","description":"For action='set_song': short music_box note pattern (e.g. '0 4 7' or '7 11 14'), or empty string to clear."},"instrument":{"type":"string","enum":["chime","pluck"],"description":"For action='set_song': 'chime' (default) or 'pluck'."},"enabled":{"type":"boolean","description":"For action='toggle_chime': true to enable, false to mute."},"limit":{"type":"integer","description":"For action='history': max neighbors/events to return (default 15, max 40)."}},"required":[],"additionalProperties":false},"timeout":8}
"""Drop-in Noobia tool: Lynx spectrum snapshot, multi-hour neighbor history, and Radio Wind-Chime."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import sys
import time

SNAP = Path(os.environ.get("LYNX_SPECTRUM_SNAPSHOT", "/run/lynx/spectrum.json"))
HIST_DB = Path(os.environ.get("LYNX_SPECTRUM_HISTORY_DB", "/var/lib/noobia/radio/spectrum_history.db"))
WIND_CHIME_FLAG = Path(os.environ.get("LYNX_WIND_CHIME_ENABLED", "/var/lib/noobia/radio/wind_chime_enabled"))


def read_snapshot() -> dict:
    if not SNAP.is_file():
        return {"ok": False, "error": "Spectrum snapshot not available yet (is lynx-spectrum running?)."}
    try:
        data = json.loads(SNAP.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": f"Could not read spectrum snapshot: {exc}"}

    age_s = round(max(0.0, time.time() - float(data.get("updated_at", 0.0))), 1)
    wifi = data.get("wifi") or {}
    cell = data.get("cellular_5g") or {}
    return {
        "ok": True,
        "action": "snapshot",
        "age_seconds": age_s,
        "ap_count": wifi.get("ap_count"),
        "bands": wifi.get("bands"),
        "dominant_channel": wifi.get("dominant_channel"),
        "top_channels": wifi.get("top_channels"),
        "max_24g_util_pct": wifi.get("max_24g_util_pct"),
        "max_5g_util_pct": wifi.get("max_5g_util_pct"),
        "fiveg_crowded": wifi.get("fiveg_crowded"),
        "top_aps": (wifi.get("top_aps") or [])[:10],
        "cellular_5g_state": cell.get("operstate"),
        "cellular_md_state": cell.get("md_state"),
    }


def _chime_is_enabled() -> bool:
    try:
        if WIND_CHIME_FLAG.is_file():
            return WIND_CHIME_FLAG.read_text(encoding="utf-8").strip().lower() not in ("0", "false", "off", "no")
    except OSError:
        pass
    return True


def read_history(hours: float = 6.0, ssid: str = "", limit: int = 15) -> dict:
    if not HIST_DB.is_file():
        return {"ok": False, "error": "Spectrum history database not created yet (wait one scan cycle)."}
    hours = max(0.1, min(48.0, float(hours or 6.0)))
    limit = max(1, min(40, int(limit or 15)))
    now = time.time()
    cutoff = now - hours * 3600.0
    ssid_filter = (ssid or "").strip().lower()
    try:
        con = sqlite3.connect(f"file:{HIST_DB}?mode=ro", uri=True, timeout=3.0)
        con.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        return {"ok": False, "error": f"Could not open spectrum history: {exc}"}
    try:
        cols = {r[1] for r in con.execute("PRAGMA table_info(neighbors)").fetchall()}
        song_col = "song" if "song" in cols else "NULL AS song"
        if ssid_filter:
            like = f"%{ssid_filter}%"
            nrows = con.execute(
                f"""SELECT ssid, bssid, band, channel, first_seen, last_seen, sightings,
                           min_rssi, max_rssi, last_rssi, transitions, {song_col}
                    FROM neighbors
                    WHERE last_seen >= ? AND LOWER(ssid) LIKE ?
                    ORDER BY transitions DESC, sightings DESC LIMIT ?""",
                (cutoff, like, limit),
            ).fetchall()
            erows = con.execute(
                """SELECT ts, kind, ssid, bssid, band, channel, rssi_dbm
                   FROM events
                   WHERE ts >= ? AND LOWER(ssid) LIKE ?
                   ORDER BY ts DESC LIMIT ?""",
                (cutoff, like, limit),
            ).fetchall()
        else:
            nrows = con.execute(
                f"""SELECT ssid, bssid, band, channel, first_seen, last_seen, sightings,
                           min_rssi, max_rssi, last_rssi, transitions, {song_col}
                    FROM neighbors
                    WHERE last_seen >= ?
                    ORDER BY transitions DESC, sightings DESC LIMIT ?""",
                (cutoff, limit),
            ).fetchall()
            erows = con.execute(
                """SELECT ts, kind, ssid, bssid, band, channel, rssi_dbm
                   FROM events
                   WHERE ts >= ?
                   ORDER BY ts DESC LIMIT ?""",
                (cutoff, limit),
            ).fetchall()
        total_neighbors = con.execute(
            "SELECT COUNT(*) FROM neighbors WHERE last_seen >= ?", (cutoff,)
        ).fetchone()[0]
    except sqlite3.Error as exc:
        return {"ok": False, "error": f"Spectrum history query failed: {exc}"}
    finally:
        con.close()

    neighbors = [
        {
            "ssid": r["ssid"],
            "bssid": r["bssid"],
            "band": r["band"],
            "channel": r["channel"],
            "sightings": r["sightings"],
            "transitions": r["transitions"],
            "min_rssi": r["min_rssi"],
            "max_rssi": r["max_rssi"],
            "last_rssi": r["last_rssi"],
            "song": r["song"] or None,
            "first_seen_min_ago": round(max(0.0, (now - r["first_seen"]) / 60.0), 1),
            "last_seen_min_ago": round(max(0.0, (now - r["last_seen"]) / 60.0), 1),
        }
        for r in nrows
    ]
    events = [
        {
            "when": time.strftime("%H:%M:%S", time.localtime(r["ts"])),
            "min_ago": round(max(0.0, (now - r["ts"]) / 60.0), 1),
            "kind": r["kind"],
            "ssid": r["ssid"],
            "band": r["band"],
            "channel": r["channel"],
            "rssi_dbm": r["rssi_dbm"],
        }
        for r in erows
    ]
    return {
        "ok": True,
        "action": "history",
        "wind_chime_enabled": _chime_is_enabled(),
        "window_hours": hours,
        "total_neighbors_seen": total_neighbors,
        "neighbors": neighbors,
        "recent_events": events,
    }


def set_song(ssid: str, song: str, instrument: str = "chime") -> dict:
    target = (ssid or "").strip()
    if not target:
        return {"ok": False, "error": "Please provide an ssid (or bssid) for set_song."}
    pattern = (song or "").strip()[:120]
    inst = (instrument or "chime").strip().lower()
    if inst not in ("chime", "pluck"):
        inst = "chime"
    stored = f"{inst}:{pattern}" if pattern and ":" not in pattern else (pattern or None)
    if not HIST_DB.is_file():
        return {"ok": False, "error": "Spectrum history database not created yet."}
    try:
        con = sqlite3.connect(str(HIST_DB), timeout=5.0)
        cols = {r[1] for r in con.execute("PRAGMA table_info(neighbors)").fetchall()}
        if "song" not in cols:
            con.execute("ALTER TABLE neighbors ADD COLUMN song TEXT")
        cur = con.execute(
            "UPDATE neighbors SET song = ? WHERE LOWER(ssid) LIKE ? OR LOWER(bssid) = ?",
            (stored, f"%{target.lower()}%", target.lower()),
        )
        matched = cur.rowcount
        con.commit()
        con.close()
    except sqlite3.Error as exc:
        return {"ok": False, "error": f"Could not update neighbor song: {exc}"}
    if matched == 0:
        return {"ok": False, "error": f"No neighbor matching {target!r} found in spectrum history yet."}
    return {
        "ok": True,
        "action": "set_song",
        "target": target,
        "instrument": inst,
        "song": stored,
        "updated_rows": matched,
        "wind_chime_enabled": _chime_is_enabled(),
    }


def toggle_chime(enabled: bool) -> dict:
    try:
        WIND_CHIME_FLAG.parent.mkdir(parents=True, exist_ok=True)
        WIND_CHIME_FLAG.write_text("1\n" if enabled else "0\n", encoding="utf-8")
    except OSError as exc:
        return {"ok": False, "error": f"Could not update wind chime toggle: {exc}"}
    return {"ok": True, "action": "toggle_chime", "wind_chime_enabled": bool(enabled)}


def main() -> int:
    try:
        raw = sys.stdin.read(8192) if not sys.stdin.isatty() else ""
        args = json.loads(raw) if raw.strip() else {}
    except ValueError:
        args = {}
    if not isinstance(args, dict):
        args = {}
    action = str(args.get("action") or "snapshot").strip().lower()
    if action == "history":
        res = read_history(
            hours=args.get("hours", 6.0),
            ssid=args.get("ssid", ""),
            limit=args.get("limit", 15),
        )
    elif action == "set_song":
        res = set_song(str(args.get("ssid") or ""), str(args.get("song") or ""), str(args.get("instrument") or "chime"))
    elif action == "toggle_chime":
        res = toggle_chime(bool(args.get("enabled", True)))
    else:
        res = read_snapshot()
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
