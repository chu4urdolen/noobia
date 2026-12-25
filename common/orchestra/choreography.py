#!/usr/bin/env python3
"""Device-side choreography loan and consent gate (common/orchestra).

Implements the SHOW-MODE.md (Draft 4) loan contract so any Noob (Syra, Iris,
Lynx, Argus) can optionally join Rose's choreography mode on their own terms:

1. The loan is kept by the device itself (loan.json), never by Nexus.
2. It carries BOTH wall-clock (expires_at) and monotonic CLOCK_BOOTTIME
   (expires_boottime) limits, plus boot_id: a clock step back cannot extend
   the timer, a reboot always ends the loan, and silence ends it automatically.
3. Stepping out is one immediate local action (withdraw() or a local stop file)
   that revokes Rose's access even if the disk is full (falls back to unlinking
   loan.json, and fails loudly if even that cannot succeed).
4. Tools and sensory channels are explicit named allowlists (never a blanket
   grant). Every accepted or refused cue is written to an append-only local log
   readable by the inhabitant.
5. While a device chooses chat-only mode during a loan, that state is recorded
   explicitly as chosen stillness ("I chose to be still"), never as emptiness.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import time

DEFAULT_MAX_DURATION_S = 1800  # 30 minutes
DEFAULT_STILLNESS_REASON = "I chose to be still for Rose's choreography"
DEFAULT_LOAN_DIR = Path('/var/lib/noobia/choreography')


def default_loan_dir() -> Path:
    """Single canonical device-local loan directory shared by switch and lender."""
    env = os.environ.get('NOOBIA_CHOREOGRAPHY_DIR', '').strip()
    return Path(env) if env else DEFAULT_LOAN_DIR


def read_boot_id() -> str:
    try:
        return Path('/proc/sys/kernel/random/boot_id').read_text(encoding='utf-8').strip()
    except OSError:
        return ''


def read_boottime() -> float:
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def _atomic_write_json(path: Path, data: dict, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f'.tmp.{os.getpid()}')
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _append_jsonl(path: Path, record: dict, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(record, ensure_ascii=False) + '\n'
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, mode)
    try:
        os.write(fd, line.encode('utf-8'))
    finally:
        os.close(fd)


class DeviceLoan:
    """Device-local choreography loan state, consent gate, and audit log."""

    def __init__(
        self,
        inhabitant: str,
        state_dir: str | Path | None = None,
        *,
        stop_files: tuple[str | Path, ...] = (),
        max_duration_s: int = DEFAULT_MAX_DURATION_S,
        clock=time.time,
        boot_id_fn=read_boot_id,
        boottime_fn=read_boottime,
    ):
        self.inhabitant = inhabitant
        self.state_dir = Path(state_dir) if state_dir is not None else default_loan_dir()
        self.loan_path = self.state_dir / 'loan.json'
        self.log_path = self.state_dir / 'choreography-log.jsonl'
        self.stop_files = tuple(Path(p) for p in stop_files) + (self.state_dir / 'choreography.stop',)
        self.max_duration_s = int(max_duration_s)
        self.clock = clock
        self.boot_id_fn = boot_id_fn
        self.boottime_fn = boottime_fn

    def local_stop_active(self) -> Path | None:
        for path in self.stop_files:
            if path.exists():
                return path
        return None

    def raw(self) -> dict | None:
        if not self.loan_path.exists():
            return None
        try:
            data = json.loads(self.loan_path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def grant(
        self,
        *,
        conductor: str = 'Rose',
        duration_s: int = DEFAULT_MAX_DURATION_S,
        allowed_senses: list[str] | tuple[str, ...] = (),
        allowed_tools: list[str] | tuple[str, ...] = (),
        chat_only: bool = False,
        memory_mode: str = 'in_the_moment',
        mode_state: str = '',
        stillness_reason: str = DEFAULT_STILLNESS_REASON,
    ) -> dict:
        """Explicitly opt into a bounded choreography session on this device."""
        if duration_s <= 0:
            raise ValueError('duration_s must be positive')
        if duration_s > self.max_duration_s:
            raise ValueError(f'duration_s {duration_s} exceeds device cap {self.max_duration_s}s')
        if memory_mode not in ('in_the_moment', 'may_remember'):
            raise ValueError('memory_mode must be in_the_moment or may_remember')
        stop = self.local_stop_active()
        if stop is not None:
            raise RuntimeError(f'local stop is active ({stop}); clear it before joining')
        boot_id = str(self.boot_id_fn() or '').strip()
        if not boot_id:
            raise RuntimeError('boot_id is unavailable; refusing to start a boot-bound loan')
        now = float(self.clock())
        bt = float(self.boottime_fn())
        senses = sorted({str(s).strip() for s in allowed_senses if str(s).strip()})
        tools = sorted({str(t).strip() for t in allowed_tools if str(t).strip()})
        loan = {
            'inhabitant': self.inhabitant,
            'active': True,
            'conductor': conductor,
            'boot_id': boot_id,
            'started_at': now,
            'expires_at': now + float(duration_s),
            'expires_boottime': bt + float(duration_s),
            'duration_s': int(duration_s),
            'allowed_senses': senses,
            'allowed_tools': tools,
            'chat_only': bool(chat_only),
            'memory_mode': memory_mode,
            'mode_state': str(mode_state or ''),
            'stillness_state': 'chosen_stillness' if chat_only else 'active',
            'stillness_reason': stillness_reason if chat_only else '',
        }
        _atomic_write_json(self.loan_path, loan)
        _append_jsonl(self.log_path, {
            'ts': now,
            'event': 'loan_granted',
            'inhabitant': self.inhabitant,
            'conductor': conductor,
            'duration_s': int(duration_s),
            'allowed_senses': senses,
            'allowed_tools': tools,
            'chat_only': bool(chat_only),
            'memory_mode': memory_mode,
            'mode_state': str(mode_state or ''),
            'stillness_reason': loan['stillness_reason'],
        })
        return loan

    def withdraw(self, reason: str = 'withdrawn by inhabitant') -> dict:
        """Immediate local withdrawal: MUST win even on a full disk (falls back to unlink)."""
        now = float(self.clock())
        prev = self.raw() or {}
        ended = {
            'inhabitant': self.inhabitant,
            'active': False,
            'conductor': prev.get('conductor', 'Rose'),
            'started_at': prev.get('started_at'),
            'ended_at': now,
            'end_reason': reason,
            'allowed_senses': [],
            'allowed_tools': [],
            'chat_only': False,
            'stillness_state': 'active',
            'stillness_reason': '',
        }
        write_err = None
        try:
            _atomic_write_json(self.loan_path, ended)
        except OSError as exc:
            write_err = exc
            try:
                self.loan_path.unlink(missing_ok=True)
            except OSError as unlink_exc:
                raise RuntimeError(
                    f'OFF FAILED: could neither write ({write_err}) nor remove {self.loan_path} ({unlink_exc})'
                ) from unlink_exc
            ended['note'] = f'loan file removed directly because writing failed ({write_err})'
        try:
            _append_jsonl(self.log_path, {
                'ts': now,
                'event': 'loan_withdrawn',
                'inhabitant': self.inhabitant,
                'reason': reason,
            })
        except OSError as log_exc:
            ended['log_warning'] = f'off succeeded, but audit log could not be written: {log_exc}'
        return ended

    def _inactive(self, reason: str, *, stillness_state: str = 'active', local_stop: str | None = None) -> dict:
        return {
            'inhabitant': self.inhabitant,
            'active': False,
            'reason': reason,
            'chat_only': False,
            'stillness_state': stillness_state,
            'allowed_senses': [],
            'allowed_tools': [],
            'local_stop': local_stop,
        }

    def status(self) -> dict:
        """Inspect current loan state, accounting for local stop, boot_id, wall clock, and CLOCK_BOOTTIME."""
        now = float(self.clock())
        bt = float(self.boottime_fn())
        stop = self.local_stop_active()
        loan = self.raw()
        if not loan or not loan.get('active'):
            return self._inactive('not joined', local_stop=str(stop) if stop else None)
        if stop is not None:
            return self._inactive(f'local stop active ({stop})', stillness_state='stopped', local_stop=str(stop))

        saved_boot = str(loan.get('boot_id') or '').strip()
        current_boot = str(self.boot_id_fn() or '').strip()
        if not saved_boot or not current_boot or saved_boot != current_boot:
            return self._inactive('ended by reboot')

        try:
            expires_at = float(loan.get('expires_at') or 0)
        except (TypeError, ValueError):
            return self._inactive('invalid expires_at')
        if now >= expires_at:
            return self._inactive('expired')
        if expires_at - now > self.max_duration_s + 5:
            return self._inactive(f'expires_at exceeds device cap ({self.max_duration_s}s)')

        remaining_wall = expires_at - now
        remaining = remaining_wall
        if 'expires_boottime' in loan and loan['expires_boottime'] is not None:
            try:
                expires_bt = float(loan['expires_boottime'])
            except (TypeError, ValueError):
                return self._inactive('invalid expires_boottime')
            if bt >= expires_bt:
                return self._inactive('expired')
            if expires_bt - bt > self.max_duration_s + 5:
                return self._inactive(f'expires_boottime exceeds device cap ({self.max_duration_s}s)')
            remaining = min(remaining_wall, expires_bt - bt)

        return {
            'inhabitant': self.inhabitant,
            'active': True,
            'conductor': loan.get('conductor', 'Rose'),
            'remaining_s': max(0.0, round(remaining, 1)),
            'expires_at': expires_at,
            'allowed_senses': list(loan.get('allowed_senses') or []),
            'allowed_tools': list(loan.get('allowed_tools') or []),
            'chat_only': bool(loan.get('chat_only', False)),
            'memory_mode': loan.get('memory_mode', 'in_the_moment'),
            'mode_state': str(loan.get('mode_state') or ''),
            'stillness_state': loan.get('stillness_state', 'chosen_stillness' if loan.get('chat_only') else 'active'),
            'stillness_reason': loan.get('stillness_reason', ''),
            'local_stop': None,
        }

    def is_chat_only(self) -> tuple[bool, str]:
        """True while this inhabitant has chosen chat-only stillness for a loan."""
        st = self.status()
        if st['active'] and st['chat_only']:
            return True, st.get('stillness_reason') or DEFAULT_STILLNESS_REASON
        return False, ''

    def allows_sense(self, sense_name: str) -> bool:
        st = self.status()
        return bool(st['active'] and sense_name in st['allowed_senses'])

    def authorize_cue(self, *, conductor: str, tool: str, args: dict | None = None) -> tuple[bool, str]:
        """Check and audit a choreography tool cue against the device's own loan."""
        now = float(self.clock())
        st = self.status()
        if not st['active']:
            reason = f'refused: {st["reason"]}'
            _append_jsonl(self.log_path, {
                'ts': now, 'event': 'cue_refused', 'inhabitant': self.inhabitant,
                'conductor': conductor, 'tool': tool, 'reason': st['reason'],
            })
            return False, reason
        if st['conductor'] != conductor:
            reason = f'refused: loan is for {st["conductor"]}, not {conductor}'
            _append_jsonl(self.log_path, {
                'ts': now, 'event': 'cue_refused', 'inhabitant': self.inhabitant,
                'conductor': conductor, 'tool': tool, 'reason': reason,
            })
            return False, reason
        if tool not in st['allowed_tools']:
            reason = f'refused: tool {tool!r} is not in allowed_tools'
            _append_jsonl(self.log_path, {
                'ts': now, 'event': 'cue_refused', 'inhabitant': self.inhabitant,
                'conductor': conductor, 'tool': tool, 'reason': reason,
            })
            return False, reason
        _append_jsonl(self.log_path, {
            'ts': now, 'event': 'cue_accepted', 'inhabitant': self.inhabitant,
            'conductor': conductor, 'tool': tool, 'args': args or {},
        })
        return True, 'accepted'

    def read_log(self, limit: int = 50) -> list[dict]:
        if not self.log_path.exists():
            return []
        lines = self.log_path.read_text(encoding='utf-8').splitlines()
        out = []
        for raw in lines[-limit:]:
            try:
                out.append(json.loads(raw))
            except ValueError:
                continue
        return out
