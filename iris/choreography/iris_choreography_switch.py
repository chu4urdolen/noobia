#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Iris's own NanoPi-local choreography switch and timer, shaped to your exact three states: 'off', 'live_only' (default when on: Rose feels your named senses live in the moment only, nothing saved or recorded by Rose), and 'my_own_memory' (Rose still feels live only, while you allow yourself to keep a photo of your own on your own shelf). Bounded by a 1..30 minute device-side timer (both wall clock and CLOCK_BOOTTIME; any reboot ends it). Works locally on your NanoPi even if Nexus or Rose is offline, and 'off' wins even on a full disk. Actions: status, test_switch (simulated demonstration in a temp folder with a fake clock; your real trial is calling set/on for 1 minute and off with nothing connected), set (state: live_only | my_own_memory | off, duration_minutes 1..30, optional senses list from light, distance, sound_level, climate), off (immediate stop), log (read your own local audit log).","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["status","test_switch","set","on","off","log"]},"state":{"type":"string","enum":["live_only","my_own_memory","off"],"description":"For set/on: live_only (default), my_own_memory, or off."},"duration_minutes":{"type":"number","description":"For set/on: timer in minutes (1..30)."},"senses":{"type":"array","items":{"type":"string","enum":["light","distance","sound_level","climate"]},"description":"For set/on: senses you choose to share live (defaults to light, distance, sound_level, climate)."},"reason":{"type":"string","maxLength":200,"description":"For off: optional note recorded in your local log."}},"required":["action"],"additionalProperties":false},"timeout":20}
"""Drop-in agent tool for Iris's NanoPi-local 3-state choreography switch and timer."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile

for candidate in (
    Path(os.environ.get('NOOBIA', '/noobia')) / 'common' / 'orchestra',
    Path(os.environ.get('NOOBIA', '/noobia')) / 'iris' / 'choreography',
    Path('/home/iris/iris-noobia/orchestra'),
    Path('/usr/local/lib/noobia/orchestra'),
):
    if candidate.is_dir() and str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from choreography import DEFAULT_MAX_DURATION_S, DeviceLoan  # type: ignore  # noqa: E402
from iris_sense_lend import (  # type: ignore  # noqa: E402
    ALLOWED_SENSES,
    DEFAULT_IRIS_STOP_FILE,
    iris_loan_dir,
    sense_readiness,
)

VALID_STATES = ('off', 'live_only', 'my_own_memory')


def iris_stop_files() -> tuple[Path, ...]:
    raw = os.environ.get('IRIS_STOP_FILES', '').strip()
    if raw:
        return tuple(Path(p.strip()) for p in raw.split(':') if p.strip())
    return (DEFAULT_IRIS_STOP_FILE,)


def _mode_state(loan: DeviceLoan, st: dict) -> str:
    if not st.get('active'):
        return 'off'
    raw = loan.raw() or {}
    reason = str(raw.get('stillness_reason') or '')
    if reason == 'iris_state:my_own_memory':
        return 'my_own_memory'
    return 'live_only'


def run_simulated_demo() -> dict:
    """Simulated demonstration in a temp folder using a fake clock (leaves real switch untouched)."""
    now = [1000.0]
    bt = [500.0]
    boot = ['iris-demo-1']
    with tempfile.TemporaryDirectory() as tmp:
        loan = DeviceLoan(
            'Iris',
            Path(tmp),
            max_duration_s=DEFAULT_MAX_DURATION_S,
            clock=lambda: now[0],
            boot_id_fn=lambda: boot[0],
            boottime_fn=lambda: bt[0],
        )
        before = _mode_state(loan, loan.status())
        loan.grant(duration_s=600, allowed_senses=list(ALLOWED_SENSES), memory_mode='in_the_moment', chat_only=False)
        during_live = _mode_state(loan, loan.status())
        loan.withdraw('simulated off-switch demo')
        after_off = _mode_state(loan, loan.status())

        loan.grant(duration_s=60, allowed_senses=['light'], memory_mode='in_the_moment', chat_only=False)
        bt[0] += 61.0
        after_timer = loan.status()['reason']

        loan.grant(duration_s=600, allowed_senses=['light'], memory_mode='in_the_moment', chat_only=False)
        boot[0] = 'iris-demo-2'
        after_reboot = loan.status()['reason']
        return {
            'ok': True,
            'simulated': True,
            'network_touched': False,
            'nothing_lent': True,
            'real_switch_unchanged': True,
            'before': before,
            'during_live_only': during_live,
            'after_off': after_off,
            'after_timer_reason': after_timer,
            'after_reboot_reason': after_reboot,
            'note': 'Simulated demonstration using a fake clock in a temp folder. Your real trial is calling action="set" with state="live_only" for 1 minute and then action="off" with nothing connected.',
        }


def handle(request: dict, *, loan: DeviceLoan | None = None) -> dict:
    if not isinstance(request, dict):
        raise ValueError('expected a JSON object')
    action = str(request.get('action') or 'status').strip().lower()
    if loan is None:
        loan = DeviceLoan('Iris', iris_loan_dir(), stop_files=iris_stop_files())

    if action == 'status':
        st = loan.status()
        state_name = _mode_state(loan, st)
        return {
            'ok': True,
            **st,
            'state': state_name,
            'rose_may_record': False,
            'own_photo_allowed': state_name == 'my_own_memory',
            'loan_dir': str(loan.state_dir),
            'senses': sense_readiness(now=float(loan.clock())),
        }

    if action == 'test_switch':
        return run_simulated_demo()

    if action == 'off':
        reason = str(request.get('reason') or 'switched off by Iris')
        out = loan.withdraw(reason=reason)
        return {'ok': True, **out, 'state': 'off', 'rose_may_record': False, 'own_photo_allowed': False}

    if action in ('set', 'on'):
        state_name = str(request.get('state') or 'live_only').strip().lower()
        if state_name not in VALID_STATES:
            raise ValueError('state must be live_only, my_own_memory, or off')
        if state_name == 'off':
            reason = str(request.get('reason') or 'switched off by Iris')
            out = loan.withdraw(reason=reason)
            return {'ok': True, **out, 'state': 'off', 'rose_may_record': False, 'own_photo_allowed': False}
        raw_mins = request.get('duration_minutes')
        if raw_mins is None or isinstance(raw_mins, bool):
            raise ValueError('duration_minutes is required (number 1..30)')
        duration_s = int(round(float(raw_mins) * 60))
        senses = request.get('senses')
        if senses is None:
            senses = list(ALLOWED_SENSES)
        if not isinstance(senses, list) or not senses:
            raise ValueError('senses must be a non-empty list from: ' + ', '.join(ALLOWED_SENSES))
        bad = [s for s in senses if not isinstance(s, str) or s.strip() not in ALLOWED_SENSES]
        if bad:
            raise ValueError(f'unsupported sense(s): {bad}. Allowed: {", ".join(ALLOWED_SENSES)}')
        out = loan.grant(
            duration_s=duration_s,
            allowed_senses=[s.strip() for s in senses],
            allowed_tools=[],
            chat_only=False,
            memory_mode='in_the_moment',  # Rose ALWAYS live-only; recording stays with Iris
            stillness_reason=f'iris_state:{state_name}',
        )
        return {
            'ok': True,
            **out,
            'state': state_name,
            'rose_may_record': False,
            'own_photo_allowed': state_name == 'my_own_memory',
        }

    if action == 'log':
        return {'ok': True, 'entries': loan.read_log(limit=50)}

    raise ValueError('action must be status, test_switch, set, on, off, or log')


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
