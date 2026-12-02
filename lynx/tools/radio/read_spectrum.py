#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Read live Wi-Fi/5G spectrum analyzer snapshot and 1 Hz RSSI signal strengths across Wi-Fi, Bluetooth, and cellular/5G interfaces.","parameters":{"type":"object","properties":{},"required":[],"additionalProperties":false},"timeout":5}
"""Drop-in Noobia tool: read Lynx's live spectrum & RSSI snapshot."""

from __future__ import annotations

import json
import os
from pathlib import Path
import time

SNAP = Path(os.environ.get("LYNX_SPECTRUM_SNAPSHOT", "/run/lynx/spectrum.json"))


def main() -> int:
    if not SNAP.is_file():
        print(json.dumps({"ok": False, "error": "Spectrum snapshot not available yet (is lynx-spectrum running?)."}))
        return 0
    try:
        data = json.loads(SNAP.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": f"Could not read spectrum snapshot: {exc}"}))
        return 0

    age_s = round(max(0.0, time.time() - float(data.get("updated_at", 0.0))), 1)
    wifi = (data.get("rssi") or {}).get("wifi") or {}
    bt = (data.get("rssi") or {}).get("bluetooth") or {}
    cell = (data.get("rssi") or {}).get("cellular_5g") or {}
    spec = (data.get("spectrum") or {}).get("wifi") or {}

    print(json.dumps({
        "ok": True,
        "age_seconds": age_s,
        "wifi_rssi_dbm": wifi.get("rssi_dbm"),
        "wifi_ssid": wifi.get("ssid"),
        "wifi_channel": wifi.get("channel"),
        "wifi_band": wifi.get("band"),
        "bluetooth_present": bt.get("present"),
        "bluetooth_connected": bt.get("devices") or [],
        "cellular_5g_state": cell.get("operstate"),
        "cellular_md_state": cell.get("md_state"),
        "spectrum_ap_count": spec.get("ap_count"),
        "spectrum_bands": spec.get("bands"),
        "spectrum_dominant_channel": spec.get("dominant_channel"),
        "spectrum_top_channels": spec.get("top_channels"),
        "spectrum_top_aps": (spec.get("top_aps") or [])[:8],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
