#!/usr/bin/env python3
"""Pin and wake Nexus's TCL TV HDMI audio sink persistently after boot/restart.

On Nexus, the Renoir/Cezanne HDMI/DP audio link to the TCL TV can wake up silent
after reboot or PipeWire restart until the card profile is cycled (off -> hdmi-stereo)
and the HDMI sink is pinned as the PipeWire default, unmuted, at 90% volume.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time

CARD_NAME = "alsa_card.pci-0000_30_00.1"
SINK_NAME = "alsa_output.pci-0000_30_00.1.hdmi-stereo"
TARGET_VOLUME = "0.90"


def pw_dump() -> list[dict]:
    out = subprocess.check_output(["pw-dump"], text=True, timeout=10)
    data = json.loads(out)
    return data if isinstance(data, list) else []


def find_node(nodes: list[dict], key: str, value: str) -> dict | None:
    for obj in nodes:
        props = (obj.get("info") or {}).get("props") or {}
        if props.get(key) == value:
            return obj
    return None


def profile_index(card: dict, profile_name: str) -> int | None:
    params = (card.get("info") or {}).get("params") or {}
    for entry in params.get("EnumProfile") or []:
        if entry.get("name") == profile_name and "index" in entry:
            return int(entry["index"])
    return None


def cycle_hdmi_link() -> None:
    """Briefly cycle GNOME Mutter PowerSaveMode (1 -> 0) so the TCL TV re-locks HDMI audio."""
    base = [
        "gdbus", "call", "--session",
        "--dest", "org.gnome.Mutter.DisplayConfig",
        "--object-path", "/org/gnome/Mutter/DisplayConfig",
        "--method", "org.freedesktop.DBus.Properties.Set",
        "org.gnome.Mutter.DisplayConfig", "PowerSaveMode",
    ]
    try:
        subprocess.run(base + ["<int32 1>"], check=True, timeout=5,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(2.0)
        subprocess.run(base + ["<int32 0>"], check=True, timeout=5,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(2.0)
    except Exception:
        pass


def main() -> int:
    card = None
    for _ in range(15):
        nodes = pw_dump()
        card = find_node(nodes, "device.name", CARD_NAME)
        if card is not None:
            break
        time.sleep(1)
    if card is None:
        print(f"nexus_hdmi_audio: card {CARD_NAME} not found", file=sys.stderr)
        return 1

    cycle_hdmi_link()

    card_id = str(card["id"])
    off_idx = profile_index(card, "off")
    hdmi_idx = profile_index(card, "output:hdmi-stereo")
    if off_idx is not None and hdmi_idx is not None:
        subprocess.run(["wpctl", "set-profile", card_id, str(off_idx)], check=True, timeout=10)
        time.sleep(1.0)
        subprocess.run(["wpctl", "set-profile", card_id, str(hdmi_idx)], check=True, timeout=10)
        time.sleep(1.0)

    sink = None
    for _ in range(10):
        sink = find_node(pw_dump(), "node.name", SINK_NAME)
        if sink is not None:
            break
        time.sleep(0.5)
    if sink is None:
        print(f"nexus_hdmi_audio: sink {SINK_NAME} not found after profile cycle", file=sys.stderr)
        return 1

    sink_id = str(sink["id"])
    subprocess.run(["wpctl", "set-default", sink_id], check=True, timeout=10)
    subprocess.run(["wpctl", "set-mute", sink_id, "0"], check=True, timeout=10)
    subprocess.run(["wpctl", "set-volume", sink_id, TARGET_VOLUME], check=True, timeout=10)
    print(f"nexus_hdmi_audio: pinned sink {SINK_NAME} (id={sink_id}) unmuted vol={TARGET_VOLUME}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
