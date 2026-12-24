#!/usr/bin/env python3
"""Rose's on/off tool for Choreography Mode (normal vs choreography).

State file: ~/.config/rose-chat/choreography.json (0600, atomic).
In ``normal`` mode, Rose runs with her own Syra senses and tools only.
In ``choreography`` mode, Nexus's choreography bridge may pipe in sensory logs
from inhabitants who have explicitly opted in on their own devices, and Rose
may queue bounded tool cues to those opted-in devices within their declared
allowed_tools and device-side time limits.

Auto-expiry: if ``now >= expires_at``, mode reads as ``normal`` even if nobody
sends an ``off`` command.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import time
import uuid

MAX_DURATION_MINUTES = 30
DEFAULT_DURATION_MINUTES = 30
PARTICIPANTS_STALE_S = 120


def state_path() -> Path:
    return Path(os.environ.get('ROSE_CHOREOGRAPHY_STATE', Path.home() / '.config/rose-chat/choreography.json'))


def participants_path() -> Path:
    return Path(os.environ.get('ROSE_CHOREOGRAPHY_PARTICIPANTS',
                               Path.home() / '.local/state/noobia/choreography/participants.json'))


def cues_dir() -> Path:
    return Path(os.environ.get('ROSE_CHOREOGRAPHY_CUES',
                               Path.home() / '.local/state/noobia/choreography/cues'))


def log_path() -> Path:
    return Path(os.environ.get('ROSE_CHOREOGRAPHY_LOG',
                               Path.home() / '.local/state/noobia/choreography/rose-mode-log.jsonl'))


def _atomic_write_json(path: Path, data: dict, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f'.tmp.{os.getpid()}')
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def _append_log(record: dict) -> None:
    path = log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, (json.dumps(record, ensure_ascii=False) + '\n').encode('utf-8'))
    finally:
        os.close(fd)


def read_mode(*, clock=time.time) -> dict:
    """Read Rose's current mode; expired choreography reads as normal."""
    now = float(clock())
    path = state_path()
    if not path.exists():
        return {'mode': 'normal', 'active': False, 'reason': 'default'}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'mode': 'normal', 'active': False, 'reason': 'state file unreadable'}
    if not isinstance(data, dict) or data.get('mode') != 'choreography':
        return {
            'mode': 'normal',
            'active': False,
            'ended_at': data.get('ended_at') if isinstance(data, dict) else None,
            'note': data.get('note', '') if isinstance(data, dict) else '',
        }
    expires_at = float(data.get('expires_at') or 0)
    if now >= expires_at:
        return {
            'mode': 'normal',
            'active': False,
            'reason': 'previous choreography session expired',
            'expired_at': expires_at,
        }
    return {
        'mode': 'choreography',
        'active': True,
        'started_at': data.get('started_at'),
        'expires_at': expires_at,
        'remaining_s': max(0.0, round(expires_at - now, 1)),
        'note': data.get('note', ''),
    }


def read_participants(*, clock=time.time) -> tuple[dict, str | None]:
    """Read Nexus-synced participant snapshot; returns (participants, warning)."""
    path = participants_path()
    if not path.exists():
        return {}, 'Nexus choreography bridge has not synced participant loans yet (only Syra is local).'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}, 'Participant snapshot is unreadable.'
    updated = float(data.get('updated_at') or 0)
    age = float(clock()) - updated
    if age > PARTICIPANTS_STALE_S or age < -60:
        return {}, f'Participant snapshot is stale ({int(age)}s old); not trusting old loans.'
    parts = data.get('participants')
    if not isinstance(parts, dict):
        return {}, 'Participant snapshot has no participants map.'
    return parts, None


def handle(request: dict, *, clock=time.time) -> dict:
    if not isinstance(request, dict):
        raise ValueError('expected a JSON object')
    action = str(request.get('action') or 'status').strip().lower()
    now = float(clock())

    if action == 'status':
        mode = read_mode(clock=clock)
        parts, warning = read_participants(clock=clock)
        out = {'ok': True, **mode, 'participants': parts}
        if warning:
            out['bridge_note'] = warning
        return out

    if action in ('on', 'enter'):
        raw_mins = request.get('duration_minutes')
        if raw_mins is None:
            raw_mins = DEFAULT_DURATION_MINUTES
        try:
            mins = float(raw_mins)
        except (TypeError, ValueError):
            raise ValueError('duration_minutes must be a number')
        if mins <= 0 or mins > MAX_DURATION_MINUTES:
            raise ValueError(f'duration_minutes must be between 1 and {MAX_DURATION_MINUTES}')
        note = str(request.get('note') or '')
        duration_s = int(round(mins * 60))
        data = {
            'mode': 'choreography',
            'started_at': now,
            'expires_at': now + duration_s,
            'duration_s': duration_s,
            'note': note,
            'updated_at': now,
        }
        _atomic_write_json(state_path(), data)
        _append_log({'ts': now, 'event': 'enter_choreography', 'duration_s': duration_s, 'note': note})
        parts, warning = read_participants(clock=clock)
        out = {
            'ok': True,
            'mode': 'choreography',
            'active': True,
            'duration_s': duration_s,
            'expires_at': data['expires_at'],
            'participants': parts,
            'note': 'Choreography mode is ON. No other device is connected to this yet; for now it only sets your mode until you turn it off or the timer expires.',
        }
        if warning:
            out['bridge_note'] = warning
        return out

    if action in ('off', 'leave'):
        note = str(request.get('note') or '')
        data = {
            'mode': 'normal',
            'ended_at': now,
            'note': note,
            'updated_at': now,
        }
        _atomic_write_json(state_path(), data)
        _append_log({'ts': now, 'event': 'leave_choreography', 'note': note})
        return {
            'ok': True,
            'mode': 'normal',
            'active': False,
            'note': 'Choreography mode is OFF. Back to normal Rose mode; nothing more is piped or cued, and each loan ends on its own device.',
        }

    if action == 'cue':
        mode = read_mode(clock=clock)
        if not mode.get('active'):
            return {'ok': False, 'error': 'Choreography mode is OFF. Call action="on" first.'}
        target = str(request.get('target') or '').strip().lower()
        tool = str(request.get('tool') or '').strip()
        args = request.get('args')
        if isinstance(args, str) and args.strip():      # her tools take plain values only, so an object arrives as its text
            args = json.loads(args)
        if args in (None, ''):
            args = {}
        if not isinstance(args, dict):
            raise ValueError('args must be the text of a JSON object')
        if not target or not tool:
            raise ValueError('cue requires non-empty target and tool')
        parts, warning = read_participants(clock=clock)
        if warning:
            return {'ok': False, 'error': f'Cannot cue {target}: {warning}'}
        info = parts.get(target)
        if not isinstance(info, dict) or not info.get('active'):
            return {'ok': False, 'error': f'{target} is not opted into choreography right now.'}
        allowed = list(info.get('allowed_tools') or [])
        if tool not in allowed:
            return {'ok': False, 'error': f'{target} has not lent tool {tool!r} (allowed: {allowed}).'}
        cue_id = uuid.uuid4().hex[:12]
        cue = {
            'id': cue_id,
            'created_at': now,
            'conductor': 'Rose',
            'target': target,
            'tool': tool,
            'args': args,
        }
        _atomic_write_json(cues_dir() / f'{int(now)}-{cue_id}.json', cue)
        _append_log({'ts': now, 'event': 'cue_queued', 'id': cue_id, 'target': target, 'tool': tool})
        return {'ok': True, 'queued': True, 'id': cue_id, 'target': target, 'tool': tool}

    raise ValueError('action must be status, on, off, or cue')


def main() -> int:
    import sys
    try:
        raw = sys.stdin.read()
        request = json.loads(raw) if raw.strip() else {'action': 'status'}
        out = handle(request)
        print(json.dumps(out, ensure_ascii=False))
        return 0 if out.get('ok') else 1
    except (OSError, ValueError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
