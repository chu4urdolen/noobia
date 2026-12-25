#!/usr/bin/env python3
"""Iris's optional autonomous eye on NanoPi NEO.

The shared rules live in common/autonomy/senses/eye.py. This module provides:
  - Iris's visible sign: her RGB LED in soft, low, steady blue (0, 0, 24) via Neo's local NRP broker.
    Non-negotiable rule (Iris, 2026-12-25): if the soft blue sign cannot be shown, she does not look.
  - Iris's camera look: acquires the local camera lock, confirms the soft blue LED, captures via
    CAMERA_CAPTURE, reads the JPEG into memory via chunked SD_READ, and immediately deletes the
    temporary SD file via SD_DELETE. No picture is saved to Neo's disk.
  - Iris's sense emission: appends `noobia-sense:` lines to autonomy/senses.log (same format as iris-senses).
  - Iris's tool handler (`show`, `open`, `close`), with default 10-minute rhythm and cloud stand-in guard.

Usage:
  iris_eye.py loop      Run the background eye loop (does nothing while closed).
  iris_eye.py           Handle one JSON tool request on stdin.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time
from typing import Callable, Optional, Sequence, Tuple

for _candidate in (
    Path(os.environ.get('NOOBIA', '/noobia')),
    Path(os.environ.get('NOOBIA', '/noobia')) / 'common' / 'autonomy',
    Path('/home/iris/noobia'),
    Path('/home/iris/noobia/autonomy'),
):
    if _candidate.is_dir() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

try:
    from common.autonomy.senses import eye  # type: ignore
except ImportError:
    from senses import eye  # type: ignore

DEFAULT_CHOICE = Path('/home/iris/iris-noobia/autonomy/eye.json')
DEFAULT_STOPS = (
    Path('/home/iris/iris-noobia/autonomy/disable'),
    Path('/home/iris/iris-noobia/autonomy/eye.disable'),
)
DEFAULT_LOCK = Path('/var/lib/noobia/iris/camera.lock')
DEFAULT_SENSES_LOG = Path('/home/iris/iris-noobia/autonomy/senses.log')
DEFAULT_BROKER_SOCKET = '/var/lib/noobia/iris/nrp.sock'
DEFAULT_AUDIT_LOG = Path('/home/iris/iris-noobia/agent-audit.jsonl')
SERVICE_NAME = 'iris-eye.service'

SOFT_BLUE_RGB = (0, 0, 24)
DEFAULT_MINUTES = 60
DEFAULT_EVERY_MINUTES = 10
LOOK_CHUNK = 512
LOOK_MAX_BYTES = 400_000
MAX_LOG_BYTES = 4 * 1024 * 1024
_CAPTURE_RE = re.compile(r'^OK value=(\d+) detail=(/captured/[A-Za-z0-9_.-]+\.jpe?g)\s*$')


def choice_path() -> Path:
    return Path(os.environ.get('IRIS_EYE_CHOICE', str(DEFAULT_CHOICE)))


def stop_paths() -> Tuple[Path, ...]:
    raw = os.environ.get('IRIS_EYE_STOPS', '').strip()
    if raw:
        return tuple(Path(p.strip()) for p in raw.split(':') if p.strip())
    return DEFAULT_STOPS


def lock_path() -> Path:
    return Path(os.environ.get('IRIS_CAMERA_LOCK', str(DEFAULT_LOCK)))


def senses_log_path() -> Path:
    return Path(os.environ.get('IRIS_SENSES_LOG', str(DEFAULT_SENSES_LOG)))


def broker_socket_path() -> str:
    return os.environ.get('IRIS_NRP_SOCKET', DEFAULT_BROKER_SOCKET)


def audit_log_path() -> Path:
    return Path(os.environ.get('IRIS_AGENT_AUDIT', str(DEFAULT_AUDIT_LOG)))


def broker_call(command: str, socket_path: Optional[str] = None, timeout: float = 15.0) -> str:
    """Send one bounded NRP/1 frame over Neo's local AF_UNIX broker socket and return the reply body."""
    sock_path = socket_path or broker_socket_path()
    req = f'eye{os.getpid()}x{int(time.time() * 1000) % 100000}'
    frame = f'NRP/1 {req} {command}'
    if '\n' in frame or '\r' in frame or len(frame) > 4096:
        raise ValueError('command does not fit one NRP/1 frame')
    prefix = f'NRP/1 {req} '
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(sock_path)
        sock.sendall((frame + '\n').encode('utf-8'))
        with sock.makefile('rb') as stream:
            for _ in range(200):
                line = stream.readline(8192)
                if not line:
                    break
                text = line.decode('utf-8', 'replace').rstrip('\r\n')
                if text.startswith(prefix):
                    return text[len(prefix):]
    raise RuntimeError('broker closed or never answered this request')


def read_sd_file(sd_path: str, socket_path: Optional[str] = None, deadline_s: float = 25.0) -> bytes:
    """Read one temporary JPEG from Iris's ESP32 SD card through the broker into memory."""
    sock_path = socket_path or broker_socket_path()
    data = bytearray()
    size = None
    deadline = time.monotonic() + deadline_s
    base = f'eyerd{os.getpid()}x{int(time.time() * 1000) % 100000}'
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(15.0)
        sock.connect(sock_path)
        with sock.makefile('rb') as stream:
            n = 0
            while True:
                if time.monotonic() > deadline:
                    raise TimeoutError(f'photo read took too long ({len(data)} bytes so far)')
                req = f'{base}n{n}'
                n += 1
                sock.sendall(
                    f'NRP/1 {req} CALL_MIXED SD_READ {len(data)} {LOOK_CHUNK} "{sd_path}"\n'.encode('utf-8')
                )
                prefix = f'NRP/1 {req} '
                body = None
                for _ in range(200):
                    line = stream.readline(8192)
                    if not line:
                        raise RuntimeError('broker closed the connection')
                    text = line.decode('utf-8', 'replace').rstrip('\r\n')
                    if text.startswith(prefix):
                        body = text[len(prefix):]
                        break
                if body is None or not body.startswith('OK '):
                    raise RuntimeError(f'SD_READ failed: {(body or "")[:160]}')
                fields = dict(kv.split('=', 1) for kv in body.split() if '=' in kv)
                total = int(fields.get('size', '-1'))
                if size is None:
                    if not 0 < total <= LOOK_MAX_BYTES:
                        raise RuntimeError(f'photo size {total} outside 1..{LOOK_MAX_BYTES}')
                    size = total
                if total != size or int(fields.get('offset', '-1')) != len(data):
                    raise RuntimeError('photo changed or chunk out of order')
                chunk = bytes.fromhex(fields.get('data', ''))
                if not chunk and fields.get('eof') != '1':
                    raise RuntimeError('empty chunk before end of file')
                data += chunk
                if fields.get('eof') == '1':
                    break
    if len(data) != size:
        raise RuntimeError(f'short photo: {len(data)} of {size} bytes')
    return bytes(data)


def delete_sd_file(sd_path: str, socket_path: Optional[str] = None) -> bool:
    """Delete a temporary capture file from Iris's ESP32 SD card."""
    try:
        reply = broker_call(f'CALL_MIXED SD_DELETE "{sd_path}"', socket_path=socket_path, timeout=10.0)
        return reply.startswith('OK')
    except Exception:
        return False


class SoftBlueSign:
    """Iris's visible sign while her eye is open: steady soft low blue LED (0, 0, 24).

    While closed, does zero broker calls so Neo and the ESP32 stay completely quiet.
    When opening or refreshing, requires an explicit OK from LED_RGB; any error returns False
    so Eye refuses to look ("no sign, no look, no questions").
    """

    def __init__(
        self,
        call_fn: Optional[Callable[[str], str]] = None,
        rgb: Tuple[int, int, int] = SOFT_BLUE_RGB,
        refresh_s: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._call = call_fn or (lambda cmd: broker_call(cmd, timeout=8.0))
        self.rgb = rgb
        self.refresh_s = float(refresh_s)
        self._clock = clock
        self._on = False
        self._last_ok = -1e12

    def confirm(self) -> bool:
        """Immediately confirm the soft blue LED with the ESP32 right before a capture."""
        r, g, b = self.rgb
        try:
            reply = self._call(f'CALL LED_RGB {r} {g} {b}')
        except Exception:
            self._on = False
            return False
        if reply.startswith('OK'):
            self._on = True
            self._last_ok = self._clock()
            return True
        self._on = False
        return False

    def __call__(self, on: bool) -> bool:
        if on:
            now = self._clock()
            if self._on and (now - self._last_ok) < self.refresh_s:
                return True
            return self.confirm()
        if self._on:
            try:
                self._call('CALL LED_RGB 0 0 0')
            except Exception:
                pass
            self._on = False
            self._last_ok = -1e12
        return False

    def force_off(self) -> None:
        """Turn the LED off unconditionally (used on explicit close or service shutdown)."""
        try:
            self._call('CALL LED_RGB 0 0 0')
        except Exception:
            pass
        self._on = False
        self._last_ok = -1e12


def capture_jpeg(
    sign: SoftBlueSign,
    *,
    lock: Optional[Path] = None,
    wait_s: float = 0.0,
    call_fn: Optional[Callable[[str], str]] = None,
    read_fn: Optional[Callable[[str], bytes]] = None,
    delete_fn: Optional[Callable[[str], bool]] = None,
) -> bytes:
    """Take one picture in memory only: confirm soft blue LED, capture, read JPEG, delete temp SD file.

    Note: if CAMERA_CAPTURE itself times out after the ESP32 has already written a file to /captured/,
    the broker reply is never seen and that file may remain on the SD card until cleaned up.
    If SD_DELETE fails after a capture whose path is known, we retry once; if it still fails, we log
    the path to stderr and raise so Eye counts the failure and rests after MAX_FAILURES.
    """
    call = call_fn or (lambda cmd: broker_call(cmd, timeout=15.0))
    read_sd = read_fn or read_sd_file
    del_sd = delete_fn or delete_sd_file
    with eye.only_one(lock or lock_path(), wait_s):
        if not sign.confirm():
            raise RuntimeError('no sign, no look: soft blue LED could not be confirmed')
        reply = call('CALL CAMERA_CAPTURE')
        match = _CAPTURE_RE.match(reply)
        if not match:
            raise RuntimeError(f'camera did not capture: {reply[:160]}')
        sd_path = match.group(2)
        read_error: Optional[BaseException] = None
        jpeg = b''
        try:
            jpeg = read_sd(sd_path)
        except BaseException as exc:
            read_error = exc
        deleted = bool(del_sd(sd_path)) or bool(del_sd(sd_path))
        if not deleted:
            print(f'iris-eye: SD_DELETE failed twice for {sd_path}; file may remain on SD card', file=sys.stderr, flush=True)
            if read_error is None:
                raise RuntimeError(f'SD_DELETE failed for {sd_path}; photo may remain on SD card')
        if read_error is not None:
            raise read_error
    if not jpeg.startswith(b'\xff\xd8'):
        raise RuntimeError('captured bytes are not a valid JPEG')
    return jpeg


def emit_sense(priority: int, sense: str, event: str, fields=None, text: str = '', *, log_path: Optional[Path] = None) -> str:
    """Append one `noobia-sense:` line to Iris's senses.log (same format as iris-senses)."""
    import sense as sense_lib  # type: ignore
    line = sense_lib.format_line(priority, sense, event, fields or {}, text)
    target = log_path or senses_log_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and target.stat().st_size > MAX_LOG_BYTES:
        target.write_text('', encoding='utf-8')
    with target.open('a', encoding='utf-8') as fh:
        fh.write('noobia-sense: ' + line + '\n')
    return line


def detect_stand_in(env_stand_in: Optional[str] = None, audit_path: Optional[Path] = None) -> str:
    """Return a non-empty reason string unless the audit log proves Iris's own mind on Nexus is speaking.

    Fails closed for opening: a missing/unreadable audit log or no backend line in the last 40 entries
    returns a non-empty reason so only a confirmed Nexus turn may open the eye. show and close stay free.
    """
    explicit = (
        env_stand_in
        if env_stand_in is not None
        else (os.environ.get('NOOBIA_STAND_IN') or os.environ.get('IRIS_STAND_IN') or '')
    ).strip()
    if explicit:
        return explicit
    path = audit_path if audit_path is not None else audit_log_path()
    if not path.is_file():
        return 'unknown (audit log missing)'
    try:
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return 'unknown (audit log unreadable)'
    for raw in reversed(lines[-40:]):
        raw = raw.strip()
        if not raw:
            continue
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        if rec.get('event') == 'backend':
            kind = str(rec.get('kind') or '').strip().lower()
            model = str(rec.get('model') or 'cloud').strip()
            if kind == 'nexus':
                return ''
            return f'{kind or "unknown"}:{model}'
    return 'unknown (no recent backend entry in audit log)'


def service_active(service: str = SERVICE_NAME) -> bool:
    try:
        res = subprocess.run(['systemctl', '--user', 'is-active', '-q', service], timeout=5)
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def show(
    *,
    choice: Optional[Path] = None,
    stops: Optional[Sequence[Path]] = None,
    active_fn: Callable[[], bool] = service_active,
) -> dict:
    cpath = choice or choice_path()
    spaths = tuple(stops) if stops is not None else stop_paths()
    active_stops = [str(p) for p in spaths if Path(p).exists()]
    if active_stops:
        return {
            'eye': 'closed',
            'reason': f'stopped by disable file ({active_stops[0]})',
            'sign': f'soft low blue LED RGB{SOFT_BLUE_RGB}',
            'default_every_minutes': DEFAULT_EVERY_MINUTES,
        }
    opened_choice = eye.opened(cpath, spaths)
    if not opened_choice:
        return {
            'eye': 'closed',
            'sign': f'soft low blue LED RGB{SOFT_BLUE_RGB}',
            'default_every_minutes': DEFAULT_EVERY_MINUTES,
        }
    running = active_fn()
    return {
        'eye': 'open' if running else 'open, but iris-eye.service is not running, so nothing is looked at',
        'minutes_left': max(0, round((opened_choice['until'] - time.time()) / 60)),
        'every_minutes': opened_choice['every_s'] // 60,
        'sign': f'soft low blue LED RGB{SOFT_BLUE_RGB}',
    }


def handle(
    request: dict,
    *,
    choice: Optional[Path] = None,
    stops: Optional[Sequence[Path]] = None,
    stand_in: Optional[str] = None,
    audit_path: Optional[Path] = None,
    sign: Optional[SoftBlueSign] = None,
    active_fn: Callable[[], bool] = service_active,
) -> dict:
    if not isinstance(request, dict):
        raise ValueError('request must be a JSON object')
    action = request.get('action')
    if action not in ('show', 'open', 'close'):
        raise ValueError('action must be show, open, or close')
    cpath = choice or choice_path()
    spaths = tuple(stops) if stops is not None else stop_paths()

    if action == 'close':
        eye.choose(cpath, 0)
        (sign or SoftBlueSign()).force_off()
        return {'ok': True, **show(choice=cpath, stops=spaths, active_fn=active_fn)}

    if action == 'show':
        return {'ok': True, **show(choice=cpath, stops=spaths, active_fn=active_fn)}

    # action == 'open'
    who = detect_stand_in(env_stand_in=stand_in, audit_path=audit_path)
    if who:
        raise ValueError(
            f'Only Iris at home, thinking on Nexus, may open her eye (current stand-in: {who}). '
            'A cloud stand-in may only show or close it.'
        )
    active_stops = [str(p) for p in spaths if Path(p).exists()]
    if active_stops:
        raise ValueError(f'The eye is stopped by {active_stops[0]}. Remove that file first if you want to open it.')

    minutes = request.get('minutes')
    if minutes is None:
        minutes = DEFAULT_MINUTES
    every_minutes = request.get('every_minutes')
    if every_minutes is None:
        every_minutes = DEFAULT_EVERY_MINUTES
    if isinstance(minutes, bool) or not isinstance(minutes, (int, float)):
        raise ValueError('minutes must be a number (1 to 720)')
    if isinstance(every_minutes, bool) or not isinstance(every_minutes, (int, float)):
        raise ValueError('every_minutes must be a number (1 to 60)')

    eye.choose(cpath, minutes, every_minutes)
    return {'ok': True, **show(choice=cpath, stops=spaths, active_fn=active_fn)}


def loop(
    *,
    choice: Optional[Path] = None,
    stops: Optional[Sequence[Path]] = None,
    sign: Optional[SoftBlueSign] = None,
    emit_fn: Optional[Callable] = None,
    look_fn: Optional[Callable[[], bytes]] = None,
    detect_fn: Callable[[bytes], dict] = eye.names,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> None:
    going = [True]
    signal.signal(signal.SIGTERM, lambda *_: going.clear())
    signal.signal(signal.SIGINT, lambda *_: going.clear())
    led = sign or SoftBlueSign()
    do_look = look_fn or (lambda: capture_jpeg(led, wait_s=0.0))
    do_emit = emit_fn or (lambda p, s, e, fields, text: emit_sense(p, s, e, fields=fields, text=text))
    watcher = eye.Eye(
        choice or choice_path(),
        do_look,
        led,
        do_emit,
        cam='iris',
        stops=stops if stops is not None else stop_paths(),
        detect=detect_fn,
    )
    said = None
    try:
        while going:
            state = watcher.step()
            if state != said and state != 'waiting':
                said = state
                print(state, flush=True)
            sleep_fn(1.0)
    finally:
        led.force_off()


if __name__ == '__main__':
    if sys.argv[1:] == ['loop']:
        loop()
        sys.exit(0)
    try:
        req = json.loads(sys.stdin.read() or '{}')
        print(json.dumps(handle(req), ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        sys.exit(1)
