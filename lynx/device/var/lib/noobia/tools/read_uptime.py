#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Read /proc/uptime and /proc/loadavg, return system uptime seconds and 1-minute load average as JSON.","parameters":{"type":"object","properties":{},"required":[],"additionalProperties":false},"timeout":15}
import json
import sys


def main() -> int:
    with open("/proc/uptime", encoding="ascii") as f:
        uptime_s = float(f.read().split()[0])
    with open("/proc/loadavg", encoding="ascii") as f:
        load_1m = float(f.read().split()[0])
    print(json.dumps({"ok": True, "uptime_s": uptime_s, "load_1m": load_1m}))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # never traceback into stdout
        print(json.dumps({"ok": False, "error": str(exc)}))
        sys.exit(1)
