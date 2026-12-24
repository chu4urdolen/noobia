#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Your own device-side off-switch, timer, and sense filter for Rose's choreography mode. Runs locally on your device even if Nexus or Rose is offline. Nothing leaves your device unless you turn this switch ON for the exact senses you name. Actions: status (see whether switch is on/off, timer left, named senses, memory_mode); test_switch (dry-run locally on a temporary folder with zero network traffic so you can try the switch, timer, and filter alone before ever turning it on); on (start a timed loan with duration_minutes 1..30, explicit senses list, memory_mode 'in_the_moment' [default] or 'may_remember', optional chat_only=false); off (immediate local off-switch, stops everything at once without asking anyone); log (read your own local choreography audit log).","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["status","test_switch","on","off","log"]},"duration_minutes":{"type":"number","description":"For on: timer in minutes (1..30)."},"senses":{"type":"array","items":{"type":"string"},"description":"For on: exact sense names you choose to lend (e.g. light, sound, motion, proximity, compass, wifi). Anything not named stays on your device."},"memory_mode":{"type":"string","enum":["in_the_moment","may_remember"],"description":"For on: in_the_moment (default: Rose feels it only in the moment, not kept) or may_remember."},"chat_only":{"type":"boolean","description":"For on: optional separate choice (default false)."},"reason":{"type":"string","maxLength":200,"description":"For off: optional note recorded in your local log."}},"required":["action"],"additionalProperties":false},"timeout":20}
"""Drop-in agent tool for an inhabitant's own device-side choreography off-switch and timer."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile

for candidate in (
    Path(os.environ.get('NOOBIA', '/noobia')) / 'common' / 'orchestra',
    Path('/usr/local/lib/noobia/orchestra'),
    Path.home() / 'noobia' / 'orchestra',
):
    if (candidate / 'choreography.py').is_file():
        sys.path.insert(0, str(candidate))
        break

from choreography import DEFAULT_MAX_DURATION_S, DeviceLoan  # type: ignore  # noqa: E402
from sense_filter import filter_event  # type: ignore  # noqa: E402


def default_inhabitant() -> str:
    return os.environ.get('NOOBIA_INHABITANT', os.environ.get('NOOBIA_AGENT', 'Noob')).strip() or 'Noob'


def default_state_dir() -> Path:
    env = os.environ.get('NOOBIA_CHOREOGRAPHY_DIR')
    if env:
        return Path(env)
    return Path.home() / '.local/state/noobia/choreography'


def default_stop_files() -> tuple[Path, ...]:
    raw = os.environ.get('NOOBIA_STOP_FILES', '')
    if raw.strip():
        return tuple(Path(p.strip()) for p in raw.split(':') if p.strip())
    return (Path('/etc/noobia/autonomy.disable'),)


def run_dry_test(inhabitant: str) -> dict:
    """Let the inhabitant try the switch, timer, and filter locally with zero network traffic."""
    now = [1000.0]
    with tempfile.TemporaryDirectory() as tmp:
        loan = DeviceLoan(inhabitant, Path(tmp), max_duration_s=DEFAULT_MAX_DURATION_S, clock=lambda: now[0])
        before = loan.status()['active']
        loan.grant(
            duration_s=600,
            allowed_senses=['light', 'sound', 'motion', 'proximity', 'compass', 'wifi'],
            memory_mode='in_the_moment',
            chat_only=False,
        )
        during = loan.status()['active']
        passed_light = filter_event(loan, 'light', 'lux=42.5')
        passed_wifi = filter_event(loan, 'wifi', 'ssid="HomeNet" bssid=AA:BB:CC:DD:EE:FF count=4 strongest=-58dBm')
        passed_sound = filter_event(loan, 'sound', 'level=31dB text="private words never sent"')
        blocked_camera = filter_event(loan, 'camera', 'frame=/tmp/cam.jpg person=1')
        loan.withdraw('dry-run off-switch test')
        after_off = loan.status()['active']
        blocked_after_off = filter_event(loan, 'light', 'lux=43.0')
        return {
            'ok': True,
            'dry_run': True,
            'network_touched': False,
            'real_switch_unchanged': True,
            'before_on': before,
            'while_on': during,
            'after_off': after_off,
            'samples': {
                'light_passed': passed_light['summary'] if passed_light else None,
                'wifi_scrubbed': passed_wifi['summary'] if passed_wifi else None,
                'sound_level_only': passed_sound['summary'] if passed_sound else None,
                'camera_blocked': blocked_camera is None,
                'blocked_immediately_after_off': blocked_after_off is None,
            },
            'note': 'Local dry-run succeeded. Your real switch was not changed and nothing was sent anywhere.',
        }


def handle(request: dict, *, loan: DeviceLoan | None = None) -> dict:
    if not isinstance(request, dict):
        raise ValueError('expected a JSON object')
    action = str(request.get('action') or 'status').strip().lower()
    if loan is None:
        loan = DeviceLoan(default_inhabitant(), default_state_dir(), stop_files=default_stop_files())

    if action == 'status':
        return {'ok': True, **loan.status()}

    if action == 'test_switch':
        return run_dry_test(loan.inhabitant)

    if action == 'on':
        raw_mins = request.get('duration_minutes')
        if raw_mins is None:
            raise ValueError('duration_minutes is required (1..30)')
        duration_s = int(round(float(raw_mins) * 60))
        senses = request.get('senses')
        if not isinstance(senses, list) or not [s for s in senses if isinstance(s, str) and s.strip()]:
            raise ValueError('senses must be a non-empty list of the exact sense names you choose to lend')
        memory_mode = str(request.get('memory_mode') or 'in_the_moment')
        chat_only = bool(request.get('chat_only', False))
        out = loan.grant(
            duration_s=duration_s,
            allowed_senses=senses,
            allowed_tools=[],
            chat_only=chat_only,
            memory_mode=memory_mode,
        )
        return {'ok': True, **out}

    if action == 'off':
        reason = str(request.get('reason') or 'switched off by inhabitant')
        return {'ok': True, **loan.withdraw(reason=reason)}

    if action == 'log':
        return {'ok': True, 'entries': loan.read_log(limit=50)}

    raise ValueError('action must be status, test_switch, on, off, or log')


def main() -> int:
    try:
        raw = sys.stdin.read(65536)
        request = json.loads(raw) if raw.strip() else {'action': 'status'}
        out = handle(request)
        print(json.dumps(out, ensure_ascii=False))
        return 0 if out.get('ok') else 1
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
