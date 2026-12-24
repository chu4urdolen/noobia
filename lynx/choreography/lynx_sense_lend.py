#!/usr/bin/env python3
"""Phone-side sense lender for Lynx (lynx/choreography/lynx_sense_lend.py).

Runs ON Lynx's phone and produces Gwyn's exact wire JSON object per changed
sense line ONLY while Lynx's local DeviceLoan is active, unexpired, on the
same boot, and not stopped:

    {"from": "Lynx", "sense": "light", "text": "...", "at": <epoch>,
     "expires_at": <end of her loan, epoch>, "remember": false}

Design invariants (Lynx's terms, #2214):
- Strict 6-sense allow-list: light, sound_level, motion, proximity, compass,
  wifi_presence. Nothing else can ever leave the phone.
- Reads ONLY what Lynx's existing senses already wrote to
  /var/lib/noobia/senses/<name>/state.json (zero new hardware polling).
- Every output ``text`` is constructed solely from validated numbers and a
  small fixed vocabulary — never copied from journal or raw log strings, so
  neighbour SSIDs, MAC addresses, IPs, and spoken words can never leak.
- ``remember`` is False unless Lynx explicitly chose may_remember.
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

from choreography import DeviceLoan, _atomic_write_json  # type: ignore  # noqa: E402

ALLOWED_SENSES = ('light', 'sound_level', 'motion', 'proximity', 'compass', 'wifi_presence')

DEFAULT_SENSES_STATE_DIR = Path(os.environ.get('NOOBIA_SENSES_STATE_DIR', '/var/lib/noobia/senses'))
DEFAULT_LOAN_DIR = Path(os.environ.get('NOOBIA_CHOREOGRAPHY_DIR', '/var/lib/noobia/choreography'))
DEFAULT_STOP_FILE = Path('/etc/noobia/autonomy.disable')

_LIGHT_MODES = {'dark', 'dim', 'bright'}
_PROX_STATES = {'near', 'far'}
_MOTION_ACTIVITIES = {'still', 'moving', 'walking', 'shaken', 'picked_up', 'set_down'}
_CARDINALS = {'N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'}


def _num(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    return f if math.isfinite(f) else None


def _read_json(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _format_light(state: dict) -> tuple[str | None, float]:
    raw = _num(state.get('last_raw'))
    ts = _num(state.get('last_ts')) or 0.0
    if raw is None:
        return None, ts
    mode = state.get('mode') if state.get('mode') in _LIGHT_MODES else None
    if mode:
        return f'light is {mode} (level {int(round(raw))})', ts
    return f'light level {int(round(raw))}', ts


def _format_sound_level(state: dict) -> tuple[str | None, float]:
    """Numeric level reading only — never words or transcripts."""
    rms = _num(state.get('last_rms'))
    peak = _num(state.get('last_peak'))
    quiet = _num(state.get('quiet_rms'))
    ts = _num(state.get('last_ts')) or 0.0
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


def _format_motion(state: dict) -> tuple[str | None, float]:
    ts = _num(state.get('last_ts')) or 0.0
    activity = state.get('activity') if state.get('activity') in _MOTION_ACTIVITIES else None
    tilts = state.get('tilts')
    tilt_val = None
    if isinstance(tilts, list) and tilts:
        tilt_val = _num(tilts[-1])
    else:
        tilt_val = _num(state.get('tilt'))
    parts = []
    if activity:
        parts.append(f'motion {activity}')
    if tilt_val is not None:
        parts.append(f'tilt {tilt_val:.1f} deg')
    if not parts:
        return None, ts
    return ', '.join(parts), ts


def _format_proximity(state: dict) -> tuple[str | None, float]:
    dist = _num(state.get('last_dist'))
    ts = _num(state.get('last_ts')) or 0.0
    if dist is None:
        return None, ts
    st = state.get('state') if state.get('state') in _PROX_STATES else None
    if st:
        return f'proximity {st} (distance {int(round(dist))})', ts
    return f'proximity distance {int(round(dist))}', ts


def _format_compass(state: dict) -> tuple[str | None, float]:
    deg = _num(state.get('heading_deg'))
    ts = _num(state.get('last_ts')) or _num(state.get('t')) or 0.0
    if deg is None:
        return None, ts
    cardinal = state.get('cardinal') if state.get('cardinal') in _CARDINALS else None
    if cardinal:
        return f'compass {cardinal} ({int(round(deg))} deg)', ts
    return f'compass heading {int(round(deg))} deg', ts


def _format_wifi_presence(state: dict) -> tuple[str | None, float]:
    """Counts and signal/nearness only — never SSIDs, BSSIDs, MACs, or IPs."""
    ts = _num(state.get('t')) or _num(state.get('last_ts')) or 0.0
    count = _num(state.get('ap_count'))
    if count is None:
        count = _num(state.get('count'))
    if count is None:
        count = _num(state.get('networks'))
    signal = _num(state.get('last_signal_dbm'))
    if signal is None:
        signal = _num(state.get('strongest_dbm'))
    parts = []
    if count is not None:
        n = max(0, int(round(count)))
        parts.append(f'{n} network{"s" if n != 1 else ""} nearby')
    if signal is not None:
        parts.append(f'strongest {int(round(signal))} dBm')
    if not parts:
        return None, ts
    return 'wifi ' + ', '.join(parts), ts


_STATE_FILES = {
    'light': ('light/state.json', _format_light),
    'sound_level': ('hearing/state.json', _format_sound_level),
    'motion': ('motion/state.json', _format_motion),
    'proximity': ('proximity/state.json', _format_proximity),
    'compass': ('magnet/state.json', _format_compass),
    'wifi_presence': ('wifi/state.json', _format_wifi_presence),
}


def collect_lent_lines(
    loan: DeviceLoan,
    senses_state_dir: Path = DEFAULT_SENSES_STATE_DIR,
    *,
    cursor_path: Path | None = None,
) -> list[dict]:
    """Read existing Lynx sense state files and build wire objects for changed allowed senses."""
    st = loan.status()
    if not st['active']:
        return []
    allowed = [s for s in st['allowed_senses'] if s in ALLOWED_SENSES]
    if not allowed:
        return []

    now = float(loan.clock())
    expires_at = float(st['expires_at'])
    remember = st.get('memory_mode') == 'may_remember'

    cursor = _read_json(cursor_path) if cursor_path else {}
    if not isinstance(cursor, dict):
        cursor = {}
    new_cursor = dict(cursor)
    emitted: list[dict] = []

    for sense in allowed:
        rel_path, formatter = _STATE_FILES[sense]
        state = _read_json(senses_state_dir / rel_path)
        if not state:
            continue
        text, ts = formatter(state)
        if not text:
            continue
        marker = f'{ts}:{text}'
        if cursor.get(sense) == marker:
            continue
        new_cursor[sense] = marker
        emitted.append({
            'from': loan.inhabitant,
            'sense': sense,
            'text': text,
            'at': ts if ts > 0 else now,
            'expires_at': expires_at,
            'remember': remember,
        })

    if cursor_path and new_cursor != cursor:
        _atomic_write_json(cursor_path, new_cursor)
    return emitted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Emit filtered, number-built sense lines for Lynx while loan is active')
    parser.add_argument('--loan-dir', type=Path, default=DEFAULT_LOAN_DIR)
    parser.add_argument('--senses-dir', type=Path, default=DEFAULT_SENSES_STATE_DIR)
    parser.add_argument('--stop-file', type=Path, default=DEFAULT_STOP_FILE)
    parser.add_argument('--outbox-dir', type=Path, default=None, help='Optional directory to spool one JSON file per line')
    args = parser.parse_args(argv)

    loan = DeviceLoan('Lynx', args.loan_dir, stop_files=(args.stop_file,))
    cursor = args.loan_dir / 'lend-cursor.json'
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
