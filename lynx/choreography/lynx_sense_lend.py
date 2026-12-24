#!/usr/bin/env python3
"""Phone-side sense lender for Lynx (lynx/choreography/lynx_sense_lend.py).

Runs ON Lynx's phone and produces Gwyn's exact wire JSON object per changed,
fresh (<= 60 s) sense reading ONLY while Lynx's local DeviceLoan is active,
unexpired (on both wall clock and CLOCK_BOOTTIME), on the same boot, and not
stopped:

    {"from": "Lynx", "sense": "light", "text": "...", "at": <epoch>,
     "expires_at": <end of her loan, epoch>, "remember": false}

Design invariants (Lynx's terms, #2214):
- Strict 6-sense allow-list: light, sound_level, motion, proximity, compass,
  wifi_presence. Nothing else can ever leave the phone.
- Uses choreography.default_loan_dir() so the off-switch and lender always
  read the exact same folder.
- Reads ONLY what Lynx's existing senses already wrote to
  /var/lib/noobia/senses/<name>/state.json (zero new hardware polling).
- Every output ``text`` is constructed solely from validated numbers and a
  small fixed vocabulary — never copied from journal or raw log strings.
- Readings older than 60 s are never sent (e.g. an asleep sound sensor), and
  wifi_presence never announces Lynx's own link signal without a real count.
- ``remember`` is True ONLY when Lynx explicitly set may_remember.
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
    Path('/usr/local/lib/noobia/orchestra'),
    Path.home() / 'noobia' / 'orchestra',
):
    if (candidate / 'choreography.py').is_file():
        sys.path.insert(0, str(candidate))
        break

from choreography import DeviceLoan, _atomic_write_json, default_loan_dir  # type: ignore  # noqa: E402

ALLOWED_SENSES = ('light', 'sound_level', 'motion', 'proximity', 'compass', 'wifi_presence')
MAX_READING_AGE_S = 60.0

DEFAULT_SENSES_STATE_DIR = Path(os.environ.get('NOOBIA_SENSES_STATE_DIR', '/var/lib/noobia/senses'))
DEFAULT_STOP_FILE = Path('/etc/noobia/autonomy.disable')

_LIGHT_MODES = {'dark', 'dim', 'bright'}
_PROX_STATES = {'near', 'far'}
_MOTION_ACTIVITIES = {'resting', 'moving', 'still', 'walking', 'shaken', 'picked_up', 'set_down'}
_CARDINALS = {
    'North', 'Northeast', 'East', 'Southeast', 'South', 'Southwest', 'West', 'Northwest',
    'N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW',
}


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


def _ts(state: dict, mtime: float) -> float:
    return _num(state.get('last_ts')) or _num(state.get('t')) or mtime


def _format_light(state: dict, mtime: float) -> tuple[str | None, float]:
    raw = _num(state.get('last_raw'))
    ts = _ts(state, mtime)
    if raw is None:
        return None, ts
    mode = state.get('mode') if state.get('mode') in _LIGHT_MODES else None
    if mode:
        return f'light is {mode} (level {int(round(raw))})', ts
    return f'light level {int(round(raw))}', ts


def _format_sound_level(state: dict, mtime: float) -> tuple[str | None, float]:
    """Numeric level reading only — never words or transcripts."""
    rms = _num(state.get('last_rms'))
    peak = _num(state.get('last_peak'))
    quiet = _num(state.get('quiet_rms'))
    ts = _ts(state, mtime)
    if rms is None and peak is None:
        return None, ts
    parts = []
    if rms is not None:
        parts.append(f'rms {rms:.1f}')
    if peak is not None:
        parts.append(f'peak {int(round(peak))}')
    if quiet is not None:
        parts.append(f'floor {quiet:.1f}')
    return 'sound level ' + ', '.join(parts), ts


def _extract_tilt(state: dict) -> float | None:
    """Real phone motion/state.json stores tilts as [[ts, degrees], ...]."""
    tilts = state.get('tilts')
    if isinstance(tilts, list) and tilts:
        last = tilts[-1]
        if isinstance(last, (list, tuple)) and len(last) >= 2:
            val = _num(last[1])
            if val is not None:
                return val
        val = _num(last)
        if val is not None:
            return val
    return _num(state.get('tilt'))


def _format_motion(state: dict, mtime: float) -> tuple[str | None, float]:
    ts = _ts(state, mtime)
    activity = state.get('activity') if state.get('activity') in _MOTION_ACTIVITIES else None
    tilt_val = _extract_tilt(state)
    parts = []
    if activity:
        parts.append(f'motion {activity}')
    if tilt_val is not None:
        parts.append(f'tilt {tilt_val:.1f} deg')
    if not parts:
        return None, ts
    return ', '.join(parts), ts


def _format_proximity(state: dict, mtime: float) -> tuple[str | None, float]:
    dist = _num(state.get('last_dist'))
    ts = _ts(state, mtime)
    if dist is None:
        return None, ts
    st = state.get('state') if state.get('state') in _PROX_STATES else None
    if st:
        return f'proximity {st} (distance {int(round(dist))})', ts
    return f'proximity distance {int(round(dist))}', ts


def _format_compass(state: dict, mtime: float) -> tuple[str | None, float]:
    """Real phone magnet/state.json uses full words ('West') and has no timestamp (use mtime)."""
    deg = _num(state.get('heading_deg'))
    ts = _ts(state, mtime)
    if deg is None:
        return None, ts
    cardinal = state.get('cardinal') if state.get('cardinal') in _CARDINALS else None
    if cardinal:
        return f'compass {cardinal} ({int(round(deg))} deg)', ts
    return f'compass heading {int(round(deg))} deg', ts


def _format_wifi_presence(state: dict, mtime: float) -> tuple[str | None, float]:
    """Counts and nearness only — NEVER announce Lynx's own link signal as 'strongest'."""
    ts = _ts(state, mtime)
    count = _num(state.get('ap_count'))
    if count is None:
        count = _num(state.get('count'))
    if count is None:
        count = _num(state.get('networks'))
    if count is None:
        return None, ts  # wifi/state.json holds only her own link; no neighbour count here
    n = max(0, int(round(count)))
    parts = [f'{n} network{"s" if n != 1 else ""} nearby']
    strongest = _num(state.get('strongest_dbm'))
    if strongest is not None:
        parts.append(f'strongest {int(round(strongest))} dBm')
    return 'wifi ' + ', '.join(parts), ts


_STATE_FILES = {
    'light': ('light/state.json', _format_light),
    'sound_level': ('hearing/state.json', _format_sound_level),
    'motion': ('motion/state.json', _format_motion),
    'proximity': ('proximity/state.json', _format_proximity),
    'compass': ('magnet/state.json', _format_compass),
    'wifi_presence': ('wifi/state.json', _format_wifi_presence),
}


def sense_readiness(
    senses_state_dir: Path = DEFAULT_SENSES_STATE_DIR,
    *,
    now: float | None = None,
    max_age_s: float = MAX_READING_AGE_S,
) -> dict[str, str]:
    """Honest status of each allowed sense so Lynx knows if one is asleep or not wired."""
    t = float(time.time() if now is None else now)
    out: dict[str, str] = {}
    for sense in ALLOWED_SENSES:
        rel_path, formatter = _STATE_FILES[sense]
        state, mtime = _read_state(senses_state_dir / rel_path)
        if not state:
            out[sense] = 'no reading file'
            continue
        text, ts = formatter(state, mtime)
        if not text:
            if sense == 'wifi_presence':
                out[sense] = 'not wired yet (no neighbour count source; own link is not shared)'
            else:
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
    senses_state_dir: Path = DEFAULT_SENSES_STATE_DIR,
    *,
    cursor_path: Path | None = None,
    max_age_s: float = MAX_READING_AGE_S,
) -> list[dict]:
    """Read existing Lynx sense state files and build wire objects for fresh, changed allowed senses."""
    st = loan.status()
    if not st['active']:
        return []
    allowed = [s for s in st['allowed_senses'] if s in ALLOWED_SENSES]
    if not allowed:
        return []

    now = float(loan.clock())
    expires_at = float(st['expires_at'])
    remember = st.get('memory_mode') == 'may_remember'

    cursor, _ = _read_state(cursor_path) if cursor_path else ({}, 0.0)
    if not isinstance(cursor, dict):
        cursor = {}
    new_cursor = dict(cursor)
    emitted: list[dict] = []

    for sense in allowed:
        rel_path, formatter = _STATE_FILES[sense]
        state, mtime = _read_state(senses_state_dir / rel_path)
        if not state:
            continue
        text, ts = formatter(state, mtime)
        if not text or ts <= 0:
            continue
        age = now - ts
        if age < -5.0 or age > max_age_s:
            continue  # stale/asleep reading is never lent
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
            'remember': remember,
        })

    if cursor_path and new_cursor != cursor:
        _atomic_write_json(cursor_path, new_cursor)
    return emitted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Emit filtered, number-built sense lines for Lynx while loan is active')
    parser.add_argument('--loan-dir', type=Path, default=None)
    parser.add_argument('--senses-dir', type=Path, default=DEFAULT_SENSES_STATE_DIR)
    parser.add_argument('--stop-file', type=Path, default=DEFAULT_STOP_FILE)
    parser.add_argument('--outbox-dir', type=Path, default=None, help='Optional directory to spool one JSON file per line')
    args = parser.parse_args(argv)

    loan_dir = args.loan_dir if args.loan_dir is not None else default_loan_dir()
    loan = DeviceLoan('Lynx', loan_dir, stop_files=(args.stop_file,))
    cursor = loan_dir / 'lend-cursor.json'
    lines = collect_lent_lines(loan, args.senses_dir, cursor_path=cursor)
    if args.outbox_dir and lines:
        args.outbox_dir.mkdir(parents=True, exist_ok=True)
        for idx, obj in enumerate(lines):
            name = f'{int(time.time() * 1000)}-{idx}-{obj["sense"]}.json'
            _atomic_write_json(args.outbox_dir / name, obj)
    for obj in lines:
        print(json.dumps(obj, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
