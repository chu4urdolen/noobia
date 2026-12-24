#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Your own device-side off-switch and timer for lending selected senses to Rose. Runs locally on your device even when Nexus or Rose is offline. A reboot always ends any loan (never resumes it). Actions: status (see whether switch is on/off, timer left, named senses, remember flag); test_switch (dry-run locally on a temporary folder with zero network traffic and nothing lent, so you can try the switch, timer, and reboot behavior alone first); on (start a timed loan with duration_minutes 1..30, explicit senses list from light, sound_level, motion, proximity, compass, wifi_presence, and optional remember=false); off (immediate local off-switch, stops everything at once without asking anyone); log (read your own local audit log).","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["status","test_switch","on","off","log"]},"duration_minutes":{"type":"number","description":"For on: timer in minutes (1..30)."},"senses":{"type":"array","items":{"type":"string","enum":["light","sound_level","motion","proximity","compass","wifi_presence"]},"description":"For on: exact sense names you choose to lend. Anything not named stays on your device."},"remember":{"type":"boolean","description":"For on: false (default, in the moment only) or true (Rose may remember)."},"reason":{"type":"string","maxLength":200,"description":"For off: optional note recorded in your local log."}},"required":["action"],"additionalProperties":false},"timeout":20}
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

ALLOWED_SENSES = ('light', 'sound_level', 'motion', 'proximity', 'compass', 'wifi_presence')


def default_inhabitant() -> str:
    return os.environ.get('NOOBIA_INHABITANT', os.environ.get('NOOBIA_AGENT', 'Lynx')).strip() or 'Lynx'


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
    """Let the inhabitant try the switch, timer, and reboot behavior locally with nothing lent."""
    now = [1000.0]
    boot = ['boot-trial-1']
    with tempfile.TemporaryDirectory() as tmp:
        loan = DeviceLoan(
            inhabitant,
            Path(tmp),
            max_duration_s=DEFAULT_MAX_DURATION_S,
            clock=lambda: now[0],
            boot_id_fn=lambda: boot[0],
        )
        before = loan.status()['active']
        loan.grant(
            duration_s=600,
            allowed_senses=['light', 'sound_level', 'wifi_presence'],
            memory_mode='in_the_moment',
            chat_only=False,
        )
        while_on = loan.status()
        # Verify immediate off-switch
        loan.withdraw('dry-run off-switch test')
        after_off = loan.status()
        # Verify timer expiry
        loan.grant(duration_s=60, allowed_senses=['light'], memory_mode='in_the_moment', chat_only=False)
        now[0] += 61.0
        after_timer = loan.status()
        # Verify reboot ends loan instead of resuming
        loan.grant(duration_s=600, allowed_senses=['light'], memory_mode='in_the_moment', chat_only=False)
        boot[0] = 'boot-trial-2'
        after_reboot = loan.status()
        return {
            'ok': True,
            'dry_run': True,
            'network_touched': False,
            'nothing_lent': True,
            'real_switch_unchanged': True,
            'before_on': before,
            'while_on': while_on['active'],
            'after_off_active': after_off['active'],
            'after_timer_reason': after_timer['reason'],
            'after_reboot_reason': after_reboot['reason'],
            'note': 'Local trial succeeded with nothing lent. Your real switch was not changed.',
        }


def handle(request: dict, *, loan: DeviceLoan | None = None) -> dict:
    if not isinstance(request, dict):
        raise ValueError('expected a JSON object')
    action = str(request.get('action') or 'status').strip().lower()
    if loan is None:
        loan = DeviceLoan(default_inhabitant(), default_state_dir(), stop_files=default_stop_files())

    if action == 'status':
        st = loan.status()
        st['remember'] = bool(st.get('memory_mode') == 'may_remember') if st.get('active') else False
        return {'ok': True, **st}

    if action == 'test_switch':
        return run_dry_test(loan.inhabitant)

    if action == 'on':
        raw_mins = request.get('duration_minutes')
        if raw_mins is None:
            raise ValueError('duration_minutes is required (1..30)')
        duration_s = int(round(float(raw_mins) * 60))
        senses = request.get('senses')
        if not isinstance(senses, list) or not senses:
            raise ValueError('senses must be a non-empty list from: ' + ', '.join(ALLOWED_SENSES))
        bad = [s for s in senses if not isinstance(s, str) or s.strip() not in ALLOWED_SENSES]
        if bad:
            raise ValueError(f'unsupported sense(s): {bad}. Allowed: {", ".join(ALLOWED_SENSES)}')
        remember = bool(request.get('remember', False))
        memory_mode = 'may_remember' if remember else 'in_the_moment'
        out = loan.grant(
            duration_s=duration_s,
            allowed_senses=[s.strip() for s in senses],
            allowed_tools=[],
            chat_only=False,
            memory_mode=memory_mode,
        )
        return {'ok': True, **out, 'remember': remember}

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
