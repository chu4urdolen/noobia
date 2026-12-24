#!/usr/bin/env python3
"""Nexus choreography bridge service (common/orchestra/choreography_bridge_service.py).

Runs on Nexus as a user service (noobia-choreography-bridge.service):
1. Reads Rose's current choreography mode (~/.config/rose-chat/choreography.json)
   from Syra over pinned SSH (verifying hostname=syra).
2. Evaluates each participant's device-local DeviceLoan (Iris, Lynx, etc.).
   Devices that have not explicitly opted in report active=False and are NEVER
   contacted, queried, or cued.
3. Syncs a fresh participants.json snapshot (with updated_at) to Syra so
   rose_choreography status always reflects live, non-stale opt-in state.
4. Drains queued cues from Syra's ~/.local/state/noobia/choreography/cues/,
   re-checking Rose's mode, session started_at, cue age, and the target
   device's own loan before dispatching (discarding stale cues cleanly).
5. Pipes any pending consented sensory summaries from opted-in devices into
   Rose's inbox on Syra.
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

from bridge import ChoreographyBridge
from choreography import DeviceLoan, _append_jsonl

DEFAULT_STATE_ROOT = Path(os.environ.get('NOOBIA_CHOREOGRAPHY_STATE_ROOT',
                                         Path.home() / '.local/state/noobia/choreography'))
DEFAULT_SYRA_HOST = os.environ.get('ROSE_SSH_HOST', 'rose')
DEFAULT_POLL_S = 10.0


class SyraTransport:
    """Pinned SSH transport to Syra for choreography state, cues, and sense delivery."""

    def __init__(self, host: str = DEFAULT_SYRA_HOST, timeout_s: int = 15):
        self.host = host
        self.timeout_s = timeout_s

    def _ssh(self, remote_cmd: str, *, stdin_text: str | None = None) -> subprocess.CompletedProcess:
        argv = [
            'ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
            '-o', 'StrictHostKeyChecking=yes',
            self.host,
            'test "$(hostname)" = syra && ' + remote_cmd,
        ]
        return subprocess.run(argv, input=stdin_text, capture_output=True, text=True, timeout=self.timeout_s)

    def read_rose_mode(self) -> dict:
        script = (
            "python3 -c 'import json, pathlib, time; "
            "p = pathlib.Path.home() / \".config/rose-chat/choreography.json\"; "
            "d = json.loads(p.read_text()) if p.exists() else {\"mode\": \"normal\"}; "
            "now = time.time(); "
            "active = d.get(\"mode\") == \"choreography\" and now < float(d.get(\"expires_at\") or 0); "
            "print(json.dumps({\"mode\": \"choreography\" if active else \"normal\", "
            "\"active\": active, \"started_at\": d.get(\"started_at\"), \"expires_at\": d.get(\"expires_at\")}))'"
        )
        res = self._ssh(script)
        if res.returncode != 0:
            raise OSError(res.stderr.strip() or f'ssh exit {res.returncode}')
        return json.loads(res.stdout)

    def write_participants(self, payload: dict) -> None:
        script = (
            "python3 -c 'import os, pathlib, sys; "
            "p = pathlib.Path.home() / \".local/state/noobia/choreography/participants.json\"; "
            "p.parent.mkdir(parents=True, exist_ok=True); "
            "tmp = p.with_name(p.name + \".tmp\"); "
            "tmp.write_text(sys.stdin.read()); os.chmod(tmp, 0o600); os.replace(tmp, p)'"
        )
        res = self._ssh(script, stdin_text=json.dumps(payload, indent=2, ensure_ascii=False) + '\n')
        if res.returncode != 0:
            raise OSError(res.stderr.strip() or f'ssh exit {res.returncode}')

    def pop_cues(self) -> list[dict]:
        """Atomically read and remove queued cue files on Syra so stale cues never linger."""
        script = (
            "python3 -c 'import json, pathlib; "
            "d = pathlib.Path.home() / \".local/state/noobia/choreography/cues\"; "
            "out = []; "
            "if d.is_dir():\n"
            "  for f in sorted(d.glob(\"*.json\")):\n"
            "    try: out.append(json.loads(f.read_text()))\n"
            "    except Exception: pass\n"
            "    f.unlink(missing_ok=True)\n"
            "print(json.dumps(out))'"
        )
        res = self._ssh(script)
        if res.returncode != 0:
            raise OSError(res.stderr.strip() or f'ssh exit {res.returncode}')
        data = json.loads(res.stdout)
        return data if isinstance(data, list) else []

    def deliver_sense(self, text: str, source: str) -> None:
        """Append one consented choreography sense item into Rose's SQLite inbox on Syra.

        Respects /etc/noobia/autonomy.disable and /etc/noobia/autonomy.rest so
        a choreography feed can never bypass Rose's pause or own rest.
        """
        payload = json.dumps({'text': text, 'source': source}, ensure_ascii=False)
        script = (
            "python3 -c '\n"
            "import json, pathlib, sys\n"
            "if any(pathlib.Path(p).exists() for p in (\"/etc/noobia/autonomy.disable\", \"/etc/noobia/autonomy.rest\")):\n"
            "    sys.exit(0)\n"
            "sys.path.insert(0, \"/noobia/rose_tools/chatbot\")\n"
            "from inbox import Inbox, DEFAULT_PATH\n"
            "d = json.loads(sys.stdin.read())\n"
            "Inbox(DEFAULT_PATH, recover=False).put(d[\"text\"], d[\"source\"], kind=\"sense\")\n"
            "'"
        )
        res = self._ssh(script, stdin_text=payload)
        if res.returncode != 0:
            raise OSError(res.stderr.strip() or f'ssh exit {res.returncode}')


class BridgeRunner:
    """Single-cycle runner (easily testable with mock transport)."""

    def __init__(
        self,
        *,
        transport,
        loans: list[DeviceLoan],
        executors: dict | None = None,
        sense_spool_dir: Path | None = None,
        log_path: Path | None = None,
        clock=time.time,
    ):
        self.transport = transport
        self.clock = clock
        self.sense_spool_dir = sense_spool_dir
        self.log_path = log_path
        self._last_mode = {'mode': 'normal', 'active': False}
        self.bridge = ChoreographyBridge(
            mode_reader=lambda: self._last_mode,
            deliver_to_rose=self.transport.deliver_sense,
            executors=executors,
            clock=clock,
        )
        for loan in loans:
            self.bridge.register(loan)

    def step(self) -> dict:
        now = float(self.clock())
        self._last_mode = self.transport.read_rose_mode()
        participants = self.bridge.participants()
        self.transport.write_participants({'updated_at': now, 'participants': participants})

        cue_results = []
        for cue in self.transport.pop_cues():
            res = self.bridge.process_queued_cue(cue)
            cue_results.append({'id': cue.get('id'), **res})
            if self.log_path is not None:
                _append_jsonl(self.log_path, {'ts': now, 'event': 'cue_processed', 'cue': cue, 'result': res})

        senses_piped = 0
        if self.sense_spool_dir and self.sense_spool_dir.is_dir():
            for path in sorted(self.sense_spool_dir.glob('*.json')):
                try:
                    ev = json.loads(path.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    path.unlink(missing_ok=True)
                    continue
                path.unlink(missing_ok=True)
                ok, _ = self.bridge.pipe_sense(
                    str(ev.get('inhabitant') or ''),
                    str(ev.get('sense') or ''),
                    str(ev.get('summary') or ''),
                )
                if ok:
                    senses_piped += 1

        return {
            'ok': True,
            'mode': self._last_mode.get('mode', 'normal'),
            'participants': {k: v['active'] for k, v in participants.items()},
            'cues_processed': len(cue_results),
            'cue_results': cue_results,
            'senses_piped': senses_piped,
        }


def default_loans(state_root: Path = DEFAULT_STATE_ROOT) -> list[DeviceLoan]:
    return [
        DeviceLoan('Iris', state_root / 'loans/iris', stop_files=(Path('/noobia/iris/private/autonomy/disable'),)),
        DeviceLoan('Lynx', state_root / 'loans/lynx', stop_files=(Path('/etc/noobia/autonomy.disable'),)),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Nexus opt-in choreography bridge for Rose')
    parser.add_argument('--once', action='store_true', help='Run one sync/dispatch cycle and exit')
    parser.add_argument('--interval', type=float, default=DEFAULT_POLL_S, help='Poll interval in seconds')
    parser.add_argument('--state-root', type=Path, default=DEFAULT_STATE_ROOT)
    parser.add_argument('--syra-host', default=DEFAULT_SYRA_HOST)
    args = parser.parse_args(argv)

    runner = BridgeRunner(
        transport=SyraTransport(host=args.syra_host),
        loans=default_loans(args.state_root),
        sense_spool_dir=args.state_root / 'sense-spool',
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
        try:
            res = runner.step()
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
        time.sleep(args.interval)


if __name__ == '__main__':
    raise SystemExit(main())
