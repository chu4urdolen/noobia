#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Read live 1 Hz RSSI signal strengths across Lynx's Wi-Fi, Bluetooth/BLE, and cellular/5G radio interfaces.","parameters":{"type":"object","properties":{},"required":[],"additionalProperties":false},"timeout":5}
"""Drop-in Noobia tool: read Lynx's live 1 Hz RSSI snapshot."""

from __future__ import annotations

import json
import os
from pathlib import Path
import time

SNAP = Path(os.environ.get("LYNX_RSSI_SNAPSHOT", "/run/lynx/rssi.json"))


def main() -> int:
    if not SNAP.is_file():
        print(json.dumps({"ok": False, "error": "RSSI snapshot not available yet (is lynx-rssi running?)."}))
        return 0
    try:
        data = json.loads(SNAP.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": f"Could not read RSSI snapshot: {exc}"}))
        return 0
    age_s = round(max(0.0, time.time() - float(data.get("updated_at", 0.0))), 1)
    wifi = data.get("wifi") or {}
    bt = data.get("bluetooth") or {}
    cell = data.get("cellular_5g") or {}
    print(json.dumps({
        "ok": True,
        "age_seconds": age_s,
        "wifi_connected": wifi.get("connected"),
        "wifi_ssid": wifi.get("ssid"),
        "wifi_rssi_dbm": wifi.get("rssi_dbm"),
        "wifi_band": wifi.get("band"),
        "wifi_channel": wifi.get("channel"),
        "bluetooth_present": bt.get("present"),
        "bluetooth_connected": bt.get("devices") or [],
        "cellular_5g_state": cell.get("operstate"),
        "cellular_md_state": cell.get("md_state"),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
