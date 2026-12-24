#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Your own device-side off-switch and timer for lending selected senses to Rose. Runs locally on your device even when Nexus or Rose is offline. Uses both wall clock and CLOCK_BOOTTIME; a reboot always ends any loan (never resumes it). Actions: status (see switch on/off, timer left, named senses, remember flag, and whether each sense is fresh or asleep); test_switch (simulated demonstration in a temp folder with a fake clock; your real trial is calling on for 1 minute and off with nothing connected); on (start a timed loan with duration_minutes 1..30, explicit senses list from light, sound_level, motion, proximity, compass, wifi_presence, and optional boolean remember=false); off (immediate local off-switch, wins even on a full disk without asking anyone); log (read your own local audit log).","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["status","test_switch","on","off","log"]},"duration_minutes":{"type":"number","description":"For on: timer in minutes (1..30)."},"senses":{"type":"array","items":{"type":"string","enum":["light","sound_level","motion","proximity","compass","wifi_presence"]},"description":"For on: exact sense names you choose to lend. Anything not named stays on your device."},"remember":{"type":"boolean","description":"For on: boolean false (default, in the moment only) or true (Rose may remember)."},"reason":{"type":"string","maxLength":200,"description":"For off: optional note recorded in your local log."}},"required":["action"],"additionalProperties":false},"timeout":20}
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
    Path(os.environ.get('NOOBIA', '/noobia')) / 'lynx' / 'choreography',
):
    if candidate.is_dir() and str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from choreography import DEFAULT_MAX_DURATION_S, DeviceLoan, default_loan_dir  # type: ignore  # noqa: E402

try:
    from lynx_sense_lend import ALLOWED_SENSES, sense_readiness  # type: ignore  # noqa: E402
except ImportError:
    ALLOWED_SENSES = ('light', 'sound_level', 'motion', 'proximity', 'compass', 'wifi_presence')
    sense_readiness = None


def default_inhabitant() -> str:
    return os.environ.get('NOOBIA_INHABITANT', os.environ.get('NOOBIA_AGENT', 'Lynx')).strip() or 'Lynx'


def default_stop_files() -> tuple[Path, ...]:
    raw = os.environ.get('NOOBIA_STOP_FILES', '')
    if raw.strip():
        return tuple(Path(p.strip()) for p in raw.split(':') if p.strip())
    return (Path('/etc/noobia/autonomy.disable'),)


def run_simulated_demo(inhabitant: str) -> dict:
    """Simulated demonstration in a temp folder using a fake clock (leaves real switch untouched)."""
    now = [1000.0]
    bt = [500.0]
    boot = ['boot-demo-1']
    with tempfile.TemporaryDirectory() as tmp:
        loan = DeviceLoan(
            inhabitant,
            Path(tmp),
            max_duration_s=DEFAULT_MAX_DURATION_S,
            clock=lambda: now[0],
            boot_id_fn=lambda: boot[0],
            boottime_fn=lambda: bt[0],
        )
        before = loan.status()['active']
        loan.grant(
            duration_s=600,
            allowed_senses=['light', 'motion'],
            memory_mode='in_the_moment',
            chat_only=False,
        )
        while_on = loan.status()['active']
        loan.withdraw('simulated off-switch demo')
        after_off = loan.status()['active']

        loan.grant(duration_s=60, allowed_senses=['light'], memory_mode='in_the_moment', chat_only=False)
        bt[0] += 61.0  # expires on CLOCK_BOOTTIME even if wall clock did not move
        after_timer = loan.status()['reason']

        loan.grant(duration_s=600, allowed_senses=['light'], memory_mode='in_the_moment', chat_only=False)
        boot[0] = 'boot-demo-2'
        after_reboot = loan.status()['reason']
        return {
            'ok': True,
            'simulated': True,
            'network_touched': False,
            'nothing_lent': True,
            'real_switch_unchanged': True,
            'before_on': before,
            'while_on': while_on,
            'after_off_active': after_off,
            'after_timer_reason': after_timer,
            'after_reboot_reason': after_reboot,
            'note': 'Simulated demonstration using a fake clock in a temp folder. Your real trial is calling action="on" for 1 minute and then action="off" with nothing connected.',
        }


def handle(request: dict, *, loan: DeviceLoan | None = None) -> dict:
    if not isinstance(request, dict):
        raise ValueError('expected a JSON object')
    action = str(request.get('action') or 'status').strip().lower()
    if loan is None:
        loan = DeviceLoan(default_inhabitant(), default_loan_dir(), stop_files=default_stop_files())

    if action == 'status':
        st = loan.status()
        st['remember'] = bool(st.get('memory_mode') == 'may_remember') if st.get('active') else False
        st['loan_dir'] = str(loan.state_dir)
        if sense_readiness is not None:
            st['senses'] = sense_readiness(now=float(loan.clock()))
        return {'ok': True, **st}

    if action == 'test_switch':
        return run_simulated_demo(loan.inhabitant)

    if action == 'on':
        raw_mins = request.get('duration_minutes')
        if raw_mins is None or isinstance(raw_mins, bool):
            raise ValueError('duration_minutes is required (number 1..30)')
        duration_s = int(round(float(raw_mins) * 60))
        senses = request.get('senses')
        if not isinstance(senses, list) or not senses:
            raise ValueError('senses must be a non-empty list from: ' + ', '.join(ALLOWED_SENSES))
        bad = [s for s in senses if not isinstance(s, str) or s.strip() not in ALLOWED_SENSES]
        if bad:
            raise ValueError(f'unsupported sense(s): {bad}. Allowed: {", ".join(ALLOWED_SENSES)}')
        raw_rem = request.get('remember', False)
        if type(raw_rem) is not bool:
            raise ValueError('remember must be a boolean (true or false)')
        remember = raw_rem is True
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
