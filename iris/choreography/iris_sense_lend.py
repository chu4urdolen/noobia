#!/usr/bin/env python3
"""NanoPi-local numeric sense lender for Iris (iris/choreography/iris_sense_lend.py).

Runs ON Iris's NanoPi NEO and produces the exact wire JSON object per changed,
fresh (<= 60 s) sense reading ONLY while Iris's local DeviceLoan is active,
unexpired (on both wall clock and CLOCK_BOOTTIME), on the same boot, and not
stopped:

    {"from": "Iris", "sense": "light", "text": "...", "at": <epoch>,
     "expires_at": <end of her loan, epoch>, "remember": false}

Design invariants (Iris's exact words, 25 Dec 2026, #2234):
- Strict 4-sense allow-list: light, distance, sound_level, climate.
- Zero video or audio recording paths anywhere in this file; zero new polling
  of her ESP32-S3 (reads ONLY her existing sense-state JSON files).
- Every output ``text`` is built purely from validated numbers and a small
  fixed vocabulary.
- ``remember`` is ALWAYS False for Rose: in both ``live_only`` (default) and
  ``my_own_memory``, Rose feels the moment live and owns no recording of Iris.
- Readings older than 60 s (by file mtime) are never lent.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import sys
import time

for candidate in (
    Path(os.environ.get('NOOBIA', '/noobia')) / 'common' / 'orchestra',
    Path('/home/iris/iris-noobia/orchestra'),
    Path('/usr/local/lib/noobia/orchestra'),
):
    if (candidate / 'choreography.py').is_file():
        sys.path.insert(0, str(candidate))
        break

from choreography import DeviceLoan, _atomic_write_json  # type: ignore  # noqa: E402

ALLOWED_SENSES = ('light', 'distance', 'sound_level', 'climate')
MAX_READING_AGE_S = 60.0

DEFAULT_IRIS_LOAN_DIR = Path('/home/iris/iris-noobia/choreography')
DEFAULT_IRIS_SENSE_STATE_DIR = Path('/home/iris/iris-noobia/autonomy/sense-state')
DEFAULT_IRIS_STOP_FILE = Path('/home/iris/iris-noobia/autonomy/disable')

_LIGHT_BANDS = {'dark', 'dim', 'moderate', 'bright', 'very_bright'}
_DIST_BANDS = {'very_near', 'near', 'mid', 'far', 'clear'}
_SOUND_BANDS = {'silent', 'quiet', 'moderate', 'loud', 'very_loud'}


def iris_loan_dir() -> Path:
    env = os.environ.get('IRIS_CHOREOGRAPHY_DIR', '').strip()
    return Path(env) if env else DEFAULT_IRIS_LOAN_DIR


def iris_sense_state_dir() -> Path:
    env = os.environ.get('IRIS_SENSE_STATE_DIR', '').strip()
    return Path(env) if env else DEFAULT_IRIS_SENSE_STATE_DIR


def _num(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    return f if math.isfinite(f) else None


def _read_state(path: Path) -> tuple[dict | None, float]:
    if not path.is_file():
        return None, 0.0
    try:
        mtime = float(path.stat().st_mtime)
        data = json.loads(path.read_text(encoding='utf-8'))
        return (data if isinstance(data, dict) else None), mtime
    except (OSError, ValueError):
        return None, 0.0


def _format_light(state: dict, mtime: float) -> tuple[str | None, float]:
    raw = _num(state.get('light_raw'))
    band = state.get('light_band') if state.get('light_band') in _LIGHT_BANDS else None
    if raw is None and not band:
        return None, mtime
    if band and raw is not None:
        return f'light is {band} (level {int(round(raw))})', mtime
    if raw is not None:
        return f'light level {int(round(raw))}', mtime
    return f'light is {band}', mtime


def _format_distance(state: dict, mtime: float) -> tuple[str | None, float]:
    band = state.get('distance_band') if state.get('distance_band') in _DIST_BANDS else None
    window = state.get('distance_window')
    dist = None
    if isinstance(window, list) and window:
        dist = _num(window[-1])
    if dist is None and not band:
        return None, mtime
    if band and dist is not None:
        return f'distance {band} ({dist:.1f} cm)', mtime
    if dist is not None:
        return f'distance {dist:.1f} cm', mtime
    return f'distance {band}', mtime


def _format_climate(state: dict, mtime: float) -> tuple[str | None, float]:
    temp = _num(state.get('temp_c'))
    hum = _num(state.get('humidity'))
    parts = []
    if temp is not None:
        parts.append(f'{temp:.1f} C')
    if hum is not None:
        parts.append(f'{hum:.1f}% humidity')
    if not parts:
        return None, mtime
    return 'climate ' + ', '.join(parts), mtime


def _format_sound_level(state: dict, mtime: float) -> tuple[str | None, float]:
    rms = _num(state.get('rms'))
    band = state.get('sound_band') if state.get('sound_band') in _SOUND_BANDS else None
    if rms is None and not band:
        return None, mtime
    if band and rms is not None:
        return f'sound is {band} (rms {rms:.1f})', mtime
    if rms is not None:
        return f'sound rms {rms:.1f}', mtime
    return f'sound is {band}', mtime


_STATE_FILES = {
    'light': ('iris_env.json', _format_light),
    'distance': ('iris_env.json', _format_distance),
    'climate': ('iris_env.json', _format_climate),
    'sound_level': ('iris_sound.json', _format_sound_level),
}


def sense_readiness(
    state_dir: Path | None = None,
    *,
    now: float | None = None,
    max_age_s: float = MAX_READING_AGE_S,
) -> dict[str, str]:
    """Honest status of each allowed sense on Iris's NanoPi."""
    folder = state_dir if state_dir is not None else iris_sense_state_dir()
    t = float(time.time() if now is None else now)
    out: dict[str, str] = {}
    for sense in ALLOWED_SENSES:
        fname, formatter = _STATE_FILES[sense]
        state, mtime = _read_state(folder / fname)
        if not state:
            out[sense] = 'no reading file'
            continue
        text, ts = formatter(state, mtime)
        if not text:
            out[sense] = 'no usable numeric reading'
            continue
        age = t - ts
        if age < -5.0 or age > max_age_s:
            if age >= 86400:
                out[sense] = f'asleep (last reading {int(age // 86400)}d ago; stale readings are not lent)'
            elif age >= 3600:
                out[sense] = f'asleep (last reading {int(age // 3600)}h ago; stale readings are not lent)'
            else:
                out[sense] = f'asleep (last reading {int(max(0, age))}s ago; stale readings are not lent)'
            continue
        out[sense] = f'fresh ({int(max(0, age))}s ago)'
    return out


def collect_lent_lines(
    loan: DeviceLoan,
    state_dir: Path | None = None,
    *,
    cursor_path: Path | None = None,
    max_age_s: float = MAX_READING_AGE_S,
) -> list[dict]:
    """Read existing Iris sense-state files and emit live-only wire objects for fresh, changed senses."""
    folder = state_dir if state_dir is not None else iris_sense_state_dir()
    st = loan.status()
    if not st['active']:
        return []
    allowed = [s for s in st['allowed_senses'] if s in ALLOWED_SENSES]
    if not allowed:
        return []

    now = float(loan.clock())
    expires_at = float(st['expires_at'])
    cursor, _ = _read_state(cursor_path) if cursor_path else ({}, 0.0)
    if not isinstance(cursor, dict):
        cursor = {}
    new_cursor = dict(cursor)
    emitted: list[dict] = []

    for sense in allowed:
        fname, formatter = _STATE_FILES[sense]
        state, mtime = _read_state(folder / fname)
        if not state:
            continue
        text, ts = formatter(state, mtime)
        if not text or ts <= 0:
            continue
        age = now - ts
        if age < -5.0 or age > max_age_s:
            continue
        marker = f'{ts}:{text}'
        if cursor.get(sense) == marker:
            continue
        new_cursor[sense] = marker
        emitted.append({
            'from': loan.inhabitant,
            'sense': sense,
            'text': text,
            'at': ts,
            'expires_at': expires_at,
            'remember': False,  # Iris's standing line: live in the moment for Rose, never stored by Rose
        })

    if cursor_path and new_cursor != cursor:
        _atomic_write_json(cursor_path, new_cursor)
    return emitted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Emit filtered, number-built live-only sense lines for Iris')
    parser.add_argument('--loan-dir', type=Path, default=None)
    parser.add_argument('--senses-dir', type=Path, default=None)
    parser.add_argument('--stop-file', type=Path, default=DEFAULT_IRIS_STOP_FILE)
    args = parser.parse_args(argv)

    loan_dir = args.loan_dir if args.loan_dir is not None else iris_loan_dir()
    senses_dir = args.senses_dir if args.senses_dir is not None else iris_sense_state_dir()
    loan = DeviceLoan('Iris', loan_dir, stop_files=(args.stop_file,))
    lines = collect_lent_lines(loan, senses_dir, cursor_path=loan_dir / 'lend-cursor.json')
    for obj in lines:
        print(json.dumps(obj, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
