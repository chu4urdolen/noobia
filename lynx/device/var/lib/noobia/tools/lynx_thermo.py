#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Read Lynx's internal temperature from thermal zones (hwmon fallback), report Celsius with a plain-language note.","parameters":{"type":"object","properties":{},"required":[],"additionalProperties":false},"timeout":15}
import glob
import json
import os
import sys


def read_temp_celsius(path):
    """Return the reading in Celsius, or None if the file is unreadable."""
    try:
        with open(path, "r", encoding="ascii") as handle:
            value = float(handle.read().strip())
    except (OSError, ValueError):
        return None
    if value >= 1000:
        return value / 1000.0
    return value


def collect_candidates():
    candidates = []
    for path in sorted(glob.glob("/sys/class/thermal/thermal_zone*/temp")):
        candidates.append((os.path.basename(os.path.dirname(path)), path))
    for path in sorted(glob.glob("/sys/class/hwmon/hwmon*/temp1")):
        candidates.append((os.path.basename(os.path.dirname(path)), path))
    return candidates


def note_for(celsius):
    if celsius < 35:
        return "cold"
    if celsius < 45:
        return "mild"
    if celsius <= 55:
        return "warm"
    return "hot"


def main():
    try:
        sys.stdin.read()
    except OSError:
        pass
    for zone_name, path in collect_candidates():
        celsius = read_temp_celsius(path)
        if celsius is not None:
            payload = {
                "ok": True,
                "celsius": round(celsius, 1),
                "zone": zone_name,
                "note": note_for(celsius),
            }
            print(json.dumps(payload))
            return 0
    print(json.dumps({"ok": False, "error": "no readable thermal zone found"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
