#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Check your own body in one go: battery and charging, temperatures and cooling, storage, uptime, your agent and job queue, and the hardware readiness of your camera, microphone, audio, display, touch, sensor hub, haptics, flashlight and USB. Returns one digest; read-only.","parameters":{"type":"object","properties":{"parts":{"type":"array","items":{"type":"string","enum":["agent","audio","battery","camera","display","flashlight","flow","haptics","microphone","peripherals","platform","queue","sensorhub","storage","thermal","thermo","touch","uptime","usb","all"]},"description":"Which parts to run (default: battery, thermal, storage, uptime, agent, queue). 'all' runs every part."}},"required":[],"additionalProperties":false},"timeout":62}
"""Lynx bundle tool check_my_body (Gwyn, 2026-12-05). Runs its parts in parallel; see _lynx_bundle.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _lynx_bundle import main  # noqa: E402

PARTS = {
    "battery": [
        "lynx_battery_status",
        {},
        8
    ],
    "thermal": [
        "lynx_thermal_status",
        {},
        8
    ],
    "thermo": [
        "lynx_thermo",
        {},
        8
    ],
    "storage": [
        "lynx_storage_status",
        {},
        8
    ],
    "uptime": [
        "read_uptime",
        {},
        5
    ],
    "platform": [
        "lynx_platform_status",
        {},
        8
    ],
    "agent": [
        "lynx_agent_health",
        {},
        5
    ],
    "queue": [
        "lynx_queue_health",
        {},
        5
    ],
    "camera": [
        "lynx_camera_status",
        {},
        10
    ],
    "microphone": [
        "lynx_mic_status",
        {},
        10
    ],
    "audio": [
        "lynx_audio_status",
        {},
        8
    ],
    "display": [
        "lynx_display_status",
        {},
        8
    ],
    "touch": [
        "lynx_touch_status",
        {},
        8
    ],
    "sensorhub": [
        "lynx_sensorhub_status",
        {},
        8
    ],
    "haptics": [
        "lynx_haptic_status",
        {},
        8
    ],
    "flashlight": [
        "lynx_flashlight_status",
        {},
        10
    ],
    "usb": [
        "lynx_usb_status",
        {},
        8
    ],
    "peripherals": [
        "lynx_peripheral_status",
        {},
        5
    ],
    "flow": [
        "lynx_flow",
        {},
        15
    ]
}
PARTS = {k: (v[0], v[1], v[2]) for k, v in PARTS.items()}
DEFAULT = ["battery", "thermal", "storage", "uptime", "agent", "queue"]

if __name__ == "__main__":
    sys.exit(main("check_my_body", PARTS, DEFAULT))
