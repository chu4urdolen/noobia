#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Read live Wi-Fi/5G spectrum analyzer snapshot (channels, widths, Wi-Fi gen, security, BSS airtime load, 5 GHz crowd status, top APs, and 5G modem state).","parameters":{"type":"object","properties":{},"required":[],"additionalProperties":false},"timeout":5}
"""Drop-in Noobia tool: read Lynx's live spectrum analyzer snapshot."""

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
    wifi = data.get("wifi") or {}
    cell = data.get("cellular_5g") or {}
    print(json.dumps({
        "ok": True,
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
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
