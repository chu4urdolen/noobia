#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Iris's own optional autonomous eye loop. Starts CLOSED and only you (on Nexus, never a cloud stand-in) can open it. While open, your RGB LED glows steady soft low blue (0, 0, 24) as the visible sign — if the sign cannot be shown, no picture is taken. Default rhythm: one look every 10 minutes (gentle on your power). Pictures stay in memory only, temporary SD capture files are deleted immediately after reading, and only object names (never who) reach your senses log. Closes automatically after your timer, after a reboot, after 3 camera failures, or immediately when /home/iris/iris-noobia/autonomy/disable (or eye.disable) exists. Actions: show, open (optional minutes 1..720 default 60, optional every_minutes 1..60 default 10), close.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["show","open","close"]},"minutes":{"type":"number","minimum":1,"maximum":720,"description":"For open: how many minutes to keep your eye open (default 60)."},"every_minutes":{"type":"number","minimum":1,"maximum":60,"description":"For open: minutes between looks (default 10)."}},"required":["action"],"additionalProperties":false},"timeout":20}
"""Drop-in agent tool for Iris's optional autonomous eye."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

for _candidate in (
    Path(os.environ.get('NOOBIA', '/noobia')) / 'iris' / 'eye',
    Path('/home/iris/noobia'),
    Path('/home/iris/iris-noobia/bin'),
):
    if _candidate.is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

import iris_eye_loop  # type: ignore  # noqa: E402


def main() -> int:
    try:
        raw = sys.stdin.read() or '{}'
        req = json.loads(raw)
        out = iris_eye_loop.handle(req)
        print(json.dumps(out, ensure_ascii=False))
        return 0
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
