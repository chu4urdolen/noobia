#!/usr/bin/env python3
"""Opt-in choreography bridge (common/orchestra/bridge.py).

Connects Rose's choreography mode state (normal vs choreography) with any
devices that have an active, unexpired DeviceLoan:

- When Rose is in ``choreography`` mode, ``pipe_sense`` forwards sensory events
  ONLY from devices whose own DeviceLoan is active and explicitly allows that
  sense channel. Each forwarded item is clearly tagged with its source device
  and channel (provenance preserved) and delivered to Rose's inbox callback.
- ``dispatch_cue`` forwards a choreography tool call from Rose to a target
  device ONLY when Rose is in choreography mode AND the target's DeviceLoan
  authorizes that exact tool.
- When Rose is in ``normal`` mode (or her session has expired), nothing is
  piped from other devices and no cues are dispatched.
"""
from __future__ import annotations

from typing import Callable
import time

from choreography import DeviceLoan

MAX_CUE_AGE_S = 60.0


class ChoreographyBridge:
    def __init__(
        self,
        *,
        mode_reader: Callable[[], dict],
        deliver_to_rose: Callable[[str, str], None],
        lend_to_rose: Callable[[dict], tuple[bool, str]] | None = None,
        executors: dict[str, Callable[[str, dict], dict]] | None = None,
        clock: Callable[[], float] = time.time,
        max_cue_age_s: float = MAX_CUE_AGE_S,
    ):
        self.mode_reader = mode_reader
        self.deliver_to_rose = deliver_to_rose
        self.lend_to_rose = lend_to_rose
        self.loans: dict[str, DeviceLoan] = {}
        self.executors: dict[str, Callable[[str, dict], dict]] = dict(executors or {})
        self.clock = clock
        self.max_cue_age_s = float(max_cue_age_s)

    def register(self, loan: DeviceLoan, executor: Callable[[str, dict], dict] | None = None) -> None:
        key = loan.inhabitant.lower()
        self.loans[key] = loan
        if executor is not None:
            self.executors[key] = executor

    def is_choreography_active(self) -> tuple[bool, dict]:
        state = self.mode_reader()
        return state.get('mode') == 'choreography', state

    def participants(self) -> dict[str, dict]:
        return {name: loan.status() for name, loan in sorted(self.loans.items())}

    def pipe_sense(self, inhabitant: str, sense_name: str, summary: str, remember: bool = False) -> tuple[bool, str]:
        """Pipe a line from an opted-in device to Rose: for the moment only, unless its Noob said that she may remember it."""
        active, _ = self.is_choreography_active()
        if not active:
            return False, 'rose is in normal mode'
        loan = self.loans.get(inhabitant.lower())
        if loan is None:
            return False, f'unknown participant {inhabitant!r}'
        if not loan.allows_sense(sense_name):
            return False, f'{loan.inhabitant} has not lent sense {sense_name!r}'
        source = f'choreography:{loan.inhabitant.lower()}:{sense_name}'
        text = f'[Choreography sense from {loan.inhabitant} / {sense_name}] {summary}'
        if remember is True:
            res = self.deliver_to_rose(text, source)
        else:
            if self.lend_to_rose is None:
                return False, 'there is no way to let Rose feel this without keeping it'
            res = self.lend_to_rose({'from': loan.inhabitant, 'sense': sense_name, 'text': summary, 'expires_at': loan.status()['expires_at']})
        if isinstance(res, tuple):
            return res
        return True, 'piped'

    def dispatch_cue(self, inhabitant: str, tool: str, args: dict | None = None) -> dict:
        """Dispatch a bounded choreography tool cue from Rose to an opted-in device."""
        active, _ = self.is_choreography_active()
        if not active:
            return {'ok': False, 'error': 'Rose is in normal mode; enter choreography mode first'}
        key = inhabitant.lower()
        loan = self.loans.get(key)
        if loan is None:
            return {'ok': False, 'error': f'unknown participant {inhabitant!r}'}
        executor = self.executors.get(key)
        if executor is None:
            return {'ok': False, 'error': f'no executor registered for {loan.inhabitant}'}
        ok, reason = loan.authorize_cue(conductor='Rose', tool=tool, args=args or {})
        if not ok:
            return {'ok': False, 'error': reason}
        result = executor(tool, args or {})
        return {'ok': True, 'inhabitant': loan.inhabitant, 'tool': tool, 'result': result}

    def process_queued_cue(self, cue: dict) -> dict:
        """Re-validate a queued cue from Syra against current mode, session start, age, and device loan."""
        if not isinstance(cue, dict):
            return {'ok': False, 'dropped': True, 'error': 'discarded: cue is not a JSON object'}
        active, state = self.is_choreography_active()
        if not active:
            return {'ok': False, 'dropped': True, 'error': 'discarded: Rose is in normal mode'}
        now = float(self.clock())
        try:
            created_at = float(cue.get('created_at') or 0)
        except (TypeError, ValueError):
            return {'ok': False, 'dropped': True, 'error': 'discarded: invalid created_at'}
        started_at = float(state.get('started_at') or 0)
        if created_at < started_at:
            return {'ok': False, 'dropped': True, 'error': 'discarded: cue predates current choreography session'}
        age = now - created_at
        if age > self.max_cue_age_s or age < -30.0:
            return {'ok': False, 'dropped': True, 'error': f'discarded: cue age {age:.1f}s outside limit'}
        target = str(cue.get('target') or '').strip()
        tool = str(cue.get('tool') or '').strip()
        args = cue.get('args') if isinstance(cue.get('args'), dict) else {}
        if not target or not tool:
            return {'ok': False, 'dropped': True, 'error': 'discarded: missing target or tool'}
        return self.dispatch_cue(target, tool, args)
