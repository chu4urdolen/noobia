#!/usr/bin/env python3
"""Nexus choreography bridge service (common/orchestra/choreography_bridge_service.py).

Runs on Nexus as a user service (noobia-choreography-bridge.service):
1. Uses ONE pinned SSH call per cycle (verifying hostname=syra) to:
   - read Rose's ~/.config/rose-chat/choreography.json,
   - write a fresh participants.json snapshot atomically to Syra, and
   - drain any queued cue files from ~/.local/state/noobia/choreography/cues/.
2. Polls once every 60 s while Rose is in normal mode (and every 10 s while in
   choreography mode) to stay light on Syra's shared Wi-Fi/Bluetooth chip.
3. Keeps NO Iris or Lynx loans on Nexus: default_loans() is empty until each
   inhabitant joins via their own device-side packet and explicit consent.
4. Any future consented sense delivery checks Syra's real pause/rest files
   (~/.config/rose-chat/autonomy.disable and autonomy.rest) before Inbox.put
   and reports 'dropped: paused' / 'dropped: resting' instead of counting it
   as piped.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from bridge import ChoreographyBridge, MAX_CUE_AGE_S
from choreography import DeviceLoan, _append_jsonl

DEFAULT_STATE_ROOT = Path(os.environ.get('NOOBIA_CHOREOGRAPHY_STATE_ROOT',
                                         Path.home() / '.local/state/noobia/choreography'))
DEFAULT_SYRA_HOST = os.environ.get('ROSE_SSH_HOST', 'rose')
SPOOL = Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')) / 'noobia-sense-spool'     # in memory: a lent line never touches a disk
NORMAL_POLL_S = 60.0
ACTIVE_POLL_S = 10.0

# Executed on Syra in a single Python process per cycle (also tested locally with temp HOME).
SYNC_SCRIPT = """
import json, os, pathlib, sys, time

req = json.loads(sys.stdin.read() or '{}')
home = pathlib.Path.home()

# 1. Read Rose's mode
mode_path = home / '.config/rose-chat/choreography.json'
try:
    raw = json.loads(mode_path.read_text(encoding='utf-8')) if mode_path.exists() else {}
except (OSError, ValueError):
    raw = {}
now = time.time()
active = isinstance(raw, dict) and raw.get('mode') == 'choreography' and now < float(raw.get('expires_at') or 0)
mode = {
    'mode': 'choreography' if active else 'normal',
    'active': active,
    'started_at': raw.get('started_at') if isinstance(raw, dict) else None,
    'expires_at': raw.get('expires_at') if isinstance(raw, dict) else None,
}

# 2. Atomically write fresh participants.json
if 'participants_payload' in req:
    p = home / '.local/state/noobia/choreography/participants.json'
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + '.tmp')
    tmp.write_text(json.dumps(req['participants_payload'], indent=2, ensure_ascii=False) + '\\n', encoding='utf-8')
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)

# 3. Drain queued cue files so stale cues never linger into a later show
cues_dir = home / '.local/state/noobia/choreography/cues'
cues = []
if cues_dir.is_dir():
    for f in sorted(cues_dir.glob('*.json')):
        try:
            cues.append(json.loads(f.read_text(encoding='utf-8')))
        except (OSError, ValueError):
            pass
        f.unlink(missing_ok=True)

print(json.dumps({'mode': mode, 'cues': cues}, ensure_ascii=False))
""".strip()

# Executed on Syra only when delivering a consented choreography sense item.
DELIVER_SENSE_SCRIPT = """
import json, os, pathlib, sys

home = pathlib.Path.home()
cfg = home / '.config/rose-chat'
if (cfg / 'autonomy.disable').exists():
    print(json.dumps({'delivered': False, 'reason': 'dropped: paused'}))
    sys.exit(0)
if (cfg / 'autonomy.rest').exists():
    print(json.dumps({'delivered': False, 'reason': 'dropped: resting'}))
    sys.exit(0)

chatbot_dir = os.environ.get('ROSE_CHATBOT_DIR', '/noobia/rose_tools/chatbot')
if chatbot_dir not in sys.path:
    sys.path.insert(0, chatbot_dir)
from inbox import Inbox, DEFAULT_PATH

d = json.loads(sys.stdin.read())
inbox_path = pathlib.Path(os.environ.get('ROSE_INBOX_PATH', str(DEFAULT_PATH)))
Inbox(inbox_path, recover=False).put(d['text'], d['source'], kind='sense')
print(json.dumps({'delivered': True, 'reason': 'piped'}))
""".strip()


# The same for a line that Rose may feel but not keep. It stays in memory on Syra (rose/chatbot/lent.py), wakes nobody and touches no inbox. Her
# ordinary pause rests her own turns, not this: a line can only stand beside a turn she is having anyway.
LEND_SENSE_SCRIPT = """
import json, os, pathlib, sys

if (pathlib.Path.home() / '.config/rose-chat/autonomy.rest').exists():
    print(json.dumps({'delivered': False, 'reason': 'dropped: resting'}))
    sys.exit(0)
sys.path.insert(0, os.environ.get('ROSE_CHATBOT_DIR', '/noobia/rose_tools/chatbot'))
import lent
lent.put(json.loads(sys.stdin.read()))
print(json.dumps({'delivered': True, 'reason': 'lent for the moment'}))
""".strip()


class SyraTransport:
    """Pinned SSH transport to Syra (one SSH per cycle)."""

    def __init__(self, host: str = DEFAULT_SYRA_HOST, timeout_s: int = 15):
        self.host = host
        self.timeout_s = timeout_s

    def _ssh_python(self, script: str, payload: dict) -> dict:
        argv = [
            'ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
            '-o', 'StrictHostKeyChecking=yes',
            self.host,
            'test "$(hostname)" = syra && python3 -c ' + _sh_quote(script),
        ]
        res = subprocess.run(
            argv,
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True,
            text=True,
            timeout=self.timeout_s,
        )
        if res.returncode != 0:
            raise OSError(res.stderr.strip() or f'ssh exit {res.returncode}')
        return json.loads(res.stdout)

    def sync_cycle(self, participants_payload: dict) -> tuple[dict, list]:
        out = self._ssh_python(SYNC_SCRIPT, {'participants_payload': participants_payload})
        return out['mode'], list(out.get('cues') or [])

    def deliver_sense(self, text: str, source: str) -> tuple[bool, str]:
        out = self._ssh_python(DELIVER_SENSE_SCRIPT, {'text': text, 'source': source})
        return bool(out.get('delivered')), str(out.get('reason') or '')

    def lend_sense(self, item: dict) -> tuple[bool, str]:
        out = self._ssh_python(LEND_SENSE_SCRIPT, item)
        return bool(out.get('delivered')), str(out.get('reason') or '')


def _sh_quote(s: str) -> str:
    return "'" + s.replace("'", "'\"'\"'") + "'"


class BridgeRunner:
    """Single-cycle runner (testable with mock or local-HOME transport)."""

    def __init__(
        self,
        *,
        transport,
        loans: list[DeviceLoan],
        executors: dict | None = None,
        sense_spool_dir: Path | None = None,
        log_path: Path | None = None,
        clock=time.time,
        max_sense_age_s: float = MAX_CUE_AGE_S,
    ):
        self.transport = transport
        self.clock = clock
        self.sense_spool_dir = sense_spool_dir
        self.log_path = log_path
        self.max_sense_age_s = float(max_sense_age_s)
        self._last_mode = {'mode': 'normal', 'active': False}
        self.bridge = ChoreographyBridge(
            mode_reader=lambda: self._last_mode,
            deliver_to_rose=self.transport.deliver_sense,
            lend_to_rose=self.transport.lend_sense,
            executors=executors,
            clock=clock,
        )
        for loan in loans:
            self.bridge.register(loan)

    def step(self) -> dict:
        now = float(self.clock())
        participants = self.bridge.participants()
        self._last_mode, cues = self.transport.sync_cycle({'updated_at': now, 'participants': participants})

        cue_results = []
        for cue in cues:
            res = self.bridge.process_queued_cue(cue)
            cue_results.append({'id': cue.get('id') if isinstance(cue, dict) else None, **res})
            if self.log_path is not None:
                _append_jsonl(self.log_path, {'ts': now, 'event': 'cue_processed', 'cue': cue, 'result': res})

        senses_piped = 0
        senses_dropped = 0
        started_at = float(self._last_mode.get('started_at') or 0)
        if self.sense_spool_dir and self.sense_spool_dir.is_dir():
            for path in sorted(self.sense_spool_dir.glob('*.json')):
                try:
                    ev = json.loads(path.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    path.unlink(missing_ok=True)
                    senses_dropped += 1
                    continue
                path.unlink(missing_ok=True)
                if not isinstance(ev, dict):
                    senses_dropped += 1
                    continue
                try:
                    ts = float(ev.get('at') or ev.get('created_at') or 0)
                except (TypeError, ValueError):
                    senses_dropped += 1
                    continue
                if ts < started_at or (now - ts) > self.max_sense_age_s or (now - ts) < -30.0:
                    senses_dropped += 1
                    continue
                ok, _ = self.bridge.pipe_sense(
                    str(ev.get('from') or ev.get('inhabitant') or ''),
                    str(ev.get('sense') or ''),
                    str(ev.get('text') or ev.get('summary') or ''),
                    remember=ev.get('remember') is True,
                )
                if ok:
                    senses_piped += 1
                else:
                    senses_dropped += 1

        return {
            'ok': True,
            'mode': self._last_mode.get('mode', 'normal'),
            'participants': {k: v['active'] for k, v in participants.items()},
            'cues_processed': len(cue_results),
            'cue_results': cue_results,
            'senses_piped': senses_piped,
            'senses_dropped': senses_dropped,
        }


def default_loans() -> list[DeviceLoan]:
    """Empty by design: loans live on each inhabitant's own device, never on Nexus."""
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Nexus opt-in choreography bridge for Rose')
    parser.add_argument('--once', action='store_true', help='Run one sync/dispatch cycle and exit')
    parser.add_argument('--normal-interval', type=float, default=NORMAL_POLL_S)
    parser.add_argument('--active-interval', type=float, default=ACTIVE_POLL_S)
    parser.add_argument('--state-root', type=Path, default=DEFAULT_STATE_ROOT)
    parser.add_argument('--syra-host', default=DEFAULT_SYRA_HOST)
    args = parser.parse_args(argv)

    runner = BridgeRunner(
        transport=SyraTransport(host=args.syra_host),
        loans=default_loans(),
        sense_spool_dir=SPOOL,
        log_path=args.state_root / 'bridge-log.jsonl',
    )
    if args.once:
        try:
            print(json.dumps(runner.step(), ensure_ascii=False))
            return 0
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
            return 1

    last_err = None
    while True:
        poll_s = args.normal_interval
        try:
            res = runner.step()
            if res.get('mode') == 'choreography':
                poll_s = args.active_interval
            if last_err is not None:
                print('Syra choreography bridge recovered', flush=True)
                last_err = None
            if res['cues_processed'] or res['senses_piped']:
                print(json.dumps(res, ensure_ascii=False), flush=True)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            err = f'{type(exc).__name__}: {exc}'
            if err != last_err:
                print(f'choreography bridge warning: {err}', flush=True)
                last_err = err
        time.sleep(poll_s)


if __name__ == '__main__':
    raise SystemExit(main())
