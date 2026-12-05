#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Feel the room around you in one go: light, how close something is, how you are lying and moving (accelerometer and gyroscope), which way you face (compass), and how loud it is. Returns one digest; read-only. Looking with your cameras is an extra part ('look').","parameters":{"type":"object","properties":{"parts":{"type":"array","items":{"type":"string","enum":["accel","compass","gyro","light","look","proximity","sound","touch","all"]},"description":"Which parts to run (default: light, proximity, accel, gyro, compass, sound). 'all' runs every part."}},"required":[],"additionalProperties":false},"timeout":62}
"""Lynx bundle tool feel_the_room (Gwyn, 2026-12-05). Runs its parts in parallel; see _lynx_bundle.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _lynx_bundle import main  # noqa: E402

PARTS = {
    "light": [
        "lynx_light_read",
        {},
        5
    ],
    "proximity": [
        "lynx_proximity_read",
        {},
        5
    ],
    "accel": [
        "lynx_motion_read",
        {
            "choice": "accel"
        },
        5
    ],
    "gyro": [
        "lynx_motion_read",
        {
            "choice": "gyro"
        },
        5
    ],
    "compass": [
        "lynx_magnetometer_read",
        {},
        5
    ],
    "sound": [
        "lynx_sample_audio_level",
        {},
        10
    ],
    "touch": [
        "lynx_touch_events",
        {},
        5
    ],
    "look": [
        "lynx_camera_photo",
        {},
        45
    ]
}
PARTS = {k: (v[0], v[1], v[2]) for k, v in PARTS.items()}
DEFAULT = ["light", "proximity", "accel", "gyro", "compass", "sound"]

if __name__ == "__main__":
    sys.exit(main("feel_the_room", PARTS, DEFAULT))
