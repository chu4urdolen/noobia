"""Tests for Iris's optional autonomous eye loop, soft blue LED sign, and drop-in tool."""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'common' / 'autonomy'))
sys.path.insert(0, str(REPO / 'iris' / 'eye'))

from common.autonomy.senses import eye  # noqa: E402
import iris_eye_loop as iris_eye  # noqa: E402


FAKE_JPEG = b'\xff\xd8\xff\xe0' + b'IRIS_TEST_FRAME' * 40 + b'\xff\xd9'


class _FakeBroker:
    """Real AF_UNIX NRP/1 broker for testing LED_RGB, CAMERA_CAPTURE, SD_READ, and SD_DELETE."""

    def __init__(self, sock_path: Path, *, led_ok: bool = True, read_fail: bool = False, delete_fail_times: int = 0):
        self.sock_path = sock_path
        self.led_ok = led_ok
        self.read_fail = read_fail
        self.delete_fail_times = delete_fail_times
        self.delete_attempts = 0
        self.commands: list[str] = []
        self.deleted: list[str] = []
        self._stop = threading.Event()
        self._srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._srv.bind(str(sock_path))
        self._srv.listen(8)
        self._srv.settimeout(0.1)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _ = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            with conn:
                conn.settimeout(2.0)
                stream = conn.makefile('rb')
                while True:
                    raw = stream.readline(4096)
                    if not raw:
                        break
                    line = raw.decode('utf-8', 'replace').strip()
                    parts = line.split(' ', 2)
                    if len(parts) < 3 or parts[0] != 'NRP/1':
                        continue
                    req_id, cmd = parts[1], parts[2]
                    self.commands.append(cmd)
                    reply = self._handle(cmd)
                    conn.sendall(f'NRP/1 {req_id} {reply}\n'.encode('utf-8'))

    def _handle(self, cmd: str) -> str:
        if cmd.startswith('CALL LED_RGB '):
            return 'OK value=0' if self.led_ok else 'ERR reason=led_fault'
        if cmd == 'CALL CAMERA_CAPTURE':
            return 'OK value=42 detail=/captured/cap_000042.jpg'
        if cmd.startswith('CALL_MIXED SD_READ '):
            if self.read_fail:
                return 'ERR reason=sd_read_error'
            toks = cmd.split()
            offset, count = int(toks[2]), int(toks[3])
            chunk = FAKE_JPEG[offset:offset + count]
            eof = 1 if offset + len(chunk) >= len(FAKE_JPEG) else 0
            return f'OK size={len(FAKE_JPEG)} offset={offset} eof={eof} data={chunk.hex()}'
        if cmd.startswith('CALL_MIXED SD_DELETE '):
            self.delete_attempts += 1
            if self.delete_attempts <= self.delete_fail_times:
                return 'ERR reason=sd_delete_busy'
            sd_path = cmd.split('"', 2)[1]
            self.deleted.append(sd_path)
            return 'OK value=1'
        return 'ERR reason=unknown'

    def close(self):
        self._stop.set()
        self._srv.close()
        self._thread.join(timeout=2.0)


class IrisEyeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.choice = self.dir / 'eye.json'
        self.disable = self.dir / 'disable'
        self.eye_disable = self.dir / 'eye.disable'
        self.lock = self.dir / 'camera.lock'
        self.senses_log = self.dir / 'senses.log'
        self.audit = self.dir / 'agent-audit.jsonl'
        self.sock = self.dir / 'nrp.sock'

    def test_closed_by_default_makes_zero_broker_calls(self):
        calls = []
        sign = iris_eye.SoftBlueSign(call_fn=lambda cmd: calls.append(cmd) or 'OK')
        watcher = eye.Eye(
            self.choice,
            lambda: iris_eye.capture_jpeg(sign, lock=self.lock),
            sign,
            lambda *a: None,
            cam='iris',
            stops=[self.disable, self.eye_disable],
            detect=lambda _: {'cup': 0.9},
        )
        self.assertEqual(watcher.step(time.time()), 'closed')
        self.assertEqual(watcher.step(time.time() + 1), 'closed')
        self.assertEqual(calls, [])

    def test_no_sign_no_look_never_captures(self):
        broker = _FakeBroker(self.sock, led_ok=False)
        self.addCleanup(broker.close)
        sign = iris_eye.SoftBlueSign(call_fn=lambda cmd: iris_eye.broker_call(cmd, socket_path=str(self.sock)))
        emitted = []
        watcher = eye.Eye(
            self.choice,
            lambda: iris_eye.capture_jpeg(
                sign,
                lock=self.lock,
                call_fn=lambda cmd: iris_eye.broker_call(cmd, socket_path=str(self.sock)),
                read_fn=lambda p: iris_eye.read_sd_file(p, socket_path=str(self.sock)),
                delete_fn=lambda p: iris_eye.delete_sd_file(p, socket_path=str(self.sock)),
            ),
            sign,
            lambda *a: emitted.append(a),
            cam='iris',
            stops=[self.disable, self.eye_disable],
            detect=lambda _: {'cup': 0.9},
        )
        eye.choose(self.choice, 60, 10)
        now = time.time()
        for i in range(4):
            watcher.step(now + i)
        self.assertFalse(any('CAMERA_CAPTURE' in c for c in broker.commands))
        self.assertEqual([e[2] for e in emitted], ['unavailable'])

    def test_full_look_cycle_over_real_broker_deletes_sd_file_and_emits_sense(self):
        broker = _FakeBroker(self.sock, led_ok=True)
        self.addCleanup(broker.close)
        sign = iris_eye.SoftBlueSign(call_fn=lambda cmd: iris_eye.broker_call(cmd, socket_path=str(self.sock)))
        seen_pictures = []
        watcher = eye.Eye(
            self.choice,
            lambda: iris_eye.capture_jpeg(
                sign,
                lock=self.lock,
                call_fn=lambda cmd: iris_eye.broker_call(cmd, socket_path=str(self.sock)),
                read_fn=lambda p: iris_eye.read_sd_file(p, socket_path=str(self.sock)),
                delete_fn=lambda p: iris_eye.delete_sd_file(p, socket_path=str(self.sock)),
            ),
            sign,
            lambda p, s, e, fields, text: iris_eye.emit_sense(p, s, e, fields=fields, text=text, log_path=self.senses_log),
            cam='iris',
            stops=[self.disable, self.eye_disable],
            detect=lambda pic: seen_pictures.append(pic) or {'cup': 0.91},
        )
        eye.choose(self.choice, 60, 10)
        self.assertEqual(watcher.step(time.time()), 'looked')
        self.assertEqual(seen_pictures, [FAKE_JPEG])
        self.assertEqual(broker.deleted, ['/captured/cap_000042.jpg'])
        self.assertIn('CALL LED_RGB 0 0 24', broker.commands)
        # First LED_RGB must come before CAMERA_CAPTURE
        self.assertLess(broker.commands.index('CALL LED_RGB 0 0 24'), broker.commands.index('CALL CAMERA_CAPTURE'))
        log_text = self.senses_log.read_text(encoding='utf-8')
        self.assertIn('noobia-sense: NOOBIA P1 camera objects.seen cam=iris n=1 | cup(0.91)', log_text)
        # Disabling closes the eye and turns LED off
        self.disable.touch()
        self.assertEqual(watcher.step(time.time() + 1), 'closed')
        self.assertEqual(broker.commands[-1], 'CALL LED_RGB 0 0 0')

    def test_sd_file_is_deleted_even_when_sd_read_fails(self):
        broker = _FakeBroker(self.sock, led_ok=True, read_fail=True)
        self.addCleanup(broker.close)
        sign = iris_eye.SoftBlueSign(call_fn=lambda cmd: iris_eye.broker_call(cmd, socket_path=str(self.sock)))
        with self.assertRaises(RuntimeError):
            iris_eye.capture_jpeg(
                sign,
                lock=self.lock,
                call_fn=lambda cmd: iris_eye.broker_call(cmd, socket_path=str(self.sock)),
                read_fn=lambda p: iris_eye.read_sd_file(p, socket_path=str(self.sock)),
                delete_fn=lambda p: iris_eye.delete_sd_file(p, socket_path=str(self.sock)),
            )
        self.assertEqual(broker.deleted, ['/captured/cap_000042.jpg'])

    def test_defaults_and_stand_in_guard(self):
        calls = []
        sign = iris_eye.SoftBlueSign(call_fn=lambda cmd: calls.append(cmd) or 'OK')
        # Nexus backend in audit log -> allowed, defaults to 10-minute rhythm
        self.audit.write_text(json.dumps({'event': 'backend', 'kind': 'nexus', 'model': 'qwen3.8-27b'}) + '\n')
        res = iris_eye.handle(
            {'action': 'open'},
            choice=self.choice,
            stops=(self.disable, self.eye_disable),
            audit_path=self.audit,
            sign=sign,
            active_fn=lambda: True,
        )
        self.assertTrue(res['ok'])
        self.assertEqual(res['eye'], 'open')
        self.assertEqual(res['every_minutes'], 10)
        self.assertEqual(res['minutes_left'], 60)

        # Cloud stand-in in audit log -> open refused, show & close allowed
        self.audit.write_text(json.dumps({'event': 'backend', 'kind': 'cloud', 'model': 'openrouter/free'}) + '\n')
        with self.assertRaises(ValueError):
            iris_eye.handle(
                {'action': 'open', 'minutes': 15},
                choice=self.choice,
                stops=(self.disable, self.eye_disable),
                audit_path=self.audit,
                sign=sign,
                active_fn=lambda: True,
            )
        shown = iris_eye.handle(
            {'action': 'show'},
            choice=self.choice,
            stops=(self.disable, self.eye_disable),
            audit_path=self.audit,
            sign=sign,
            active_fn=lambda: True,
        )
        self.assertEqual(shown['eye'], 'open')
        closed = iris_eye.handle(
            {'action': 'close'},
            choice=self.choice,
            stops=(self.disable, self.eye_disable),
            audit_path=self.audit,
            sign=sign,
            active_fn=lambda: True,
        )
        self.assertEqual(closed['eye'], 'closed')
        self.assertIn('CALL LED_RGB 0 0 0', calls)

        # Explicit stand_in env var -> refused even with nexus audit log
        self.audit.write_text(json.dumps({'event': 'backend', 'kind': 'nexus', 'model': 'qwen3.8-27b'}) + '\n')
        with self.assertRaises(ValueError):
            iris_eye.handle(
                {'action': 'open'},
                choice=self.choice,
                stops=(self.disable, self.eye_disable),
                stand_in='gpt-5.4-mini',
                audit_path=self.audit,
                sign=sign,
                active_fn=lambda: True,
            )

    def test_sd_delete_retries_once_and_fails_loudly_if_still_failing(self):
        # Fails once, succeeds on retry -> look succeeds
        broker_retry = _FakeBroker(self.sock, led_ok=True, delete_fail_times=1)
        self.addCleanup(broker_retry.close)
        sign = iris_eye.SoftBlueSign(call_fn=lambda cmd: iris_eye.broker_call(cmd, socket_path=str(self.sock)))
        pic = iris_eye.capture_jpeg(
            sign,
            lock=self.lock,
            call_fn=lambda cmd: iris_eye.broker_call(cmd, socket_path=str(self.sock)),
            read_fn=lambda p: iris_eye.read_sd_file(p, socket_path=str(self.sock)),
            delete_fn=lambda p: iris_eye.delete_sd_file(p, socket_path=str(self.sock)),
        )
        self.assertEqual(pic, FAKE_JPEG)
        self.assertEqual(broker_retry.delete_attempts, 2)
        self.assertEqual(broker_retry.deleted, ['/captured/cap_000042.jpg'])

        # Fails every time -> raises naming the file, and Eye rests after 3 failures
        sock2 = self.dir / 'nrp2.sock'
        broker_fail = _FakeBroker(sock2, led_ok=True, delete_fail_times=99)
        self.addCleanup(broker_fail.close)
        sign2 = iris_eye.SoftBlueSign(call_fn=lambda cmd: iris_eye.broker_call(cmd, socket_path=str(sock2)))
        with self.assertRaises(RuntimeError) as ctx:
            iris_eye.capture_jpeg(
                sign2,
                lock=self.lock,
                call_fn=lambda cmd: iris_eye.broker_call(cmd, socket_path=str(sock2)),
                read_fn=lambda p: iris_eye.read_sd_file(p, socket_path=str(sock2)),
                delete_fn=lambda p: iris_eye.delete_sd_file(p, socket_path=str(sock2)),
            )
        self.assertIn('/captured/cap_000042.jpg', str(ctx.exception))
        self.assertEqual(broker_fail.delete_attempts, 2)

        emitted = []
        watcher = eye.Eye(
            self.choice,
            lambda: iris_eye.capture_jpeg(
                sign2,
                lock=self.lock,
                call_fn=lambda cmd: iris_eye.broker_call(cmd, socket_path=str(sock2)),
                read_fn=lambda p: iris_eye.read_sd_file(p, socket_path=str(sock2)),
                delete_fn=lambda p: iris_eye.delete_sd_file(p, socket_path=str(sock2)),
            ),
            sign2,
            lambda *a: emitted.append(a),
            cam='iris',
            stops=[self.disable, self.eye_disable],
            detect=lambda _: {'cup': 0.9},
        )
        eye.choose(self.choice, 60, 1)
        now = time.time()
        for i in range(4):
            watcher.step(now + 60 * i)
        self.assertEqual([e[2] for e in emitted], ['unavailable'])

    def test_unknown_audit_log_fails_closed_for_open_but_allows_show_and_close(self):
        calls = []
        sign = iris_eye.SoftBlueSign(call_fn=lambda cmd: calls.append(cmd) or 'OK')
        # 1. Missing audit log
        missing = self.dir / 'does-not-exist.jsonl'
        with self.assertRaises(ValueError):
            iris_eye.handle({'action': 'open'}, choice=self.choice, stops=(self.disable,), audit_path=missing, sign=sign, active_fn=lambda: True)
        self.assertTrue(iris_eye.handle({'action': 'show'}, choice=self.choice, stops=(self.disable,), audit_path=missing, sign=sign, active_fn=lambda: True)['ok'])
        self.assertTrue(iris_eye.handle({'action': 'close'}, choice=self.choice, stops=(self.disable,), audit_path=missing, sign=sign, active_fn=lambda: True)['ok'])

        # 2. Audit log with >40 non-backend lines after a backend line
        lines = [json.dumps({'event': 'backend', 'kind': 'nexus', 'model': 'qwen3.8-27b'})]
        lines += [json.dumps({'event': 'tool', 'name': 'iris_light', 'ok': True}) for _ in range(45)]
        self.audit.write_text('\n'.join(lines) + '\n')
        with self.assertRaises(ValueError):
            iris_eye.handle({'action': 'open'}, choice=self.choice, stops=(self.disable,), audit_path=self.audit, sign=sign, active_fn=lambda: True)

    def test_disable_file_blocks_open(self):
        self.disable.touch()
        self.audit.write_text(json.dumps({'event': 'backend', 'kind': 'nexus', 'model': 'qwen3.8-27b'}) + '\n')
        with self.assertRaises(ValueError):
            iris_eye.handle(
                {'action': 'open'},
                choice=self.choice,
                stops=(self.disable, self.eye_disable),
                audit_path=self.audit,
                active_fn=lambda: True,
            )

    def test_drop_in_tool_subprocess_show_open_close(self):
        env = dict(os.environ)
        env.update({
            'NOOBIA': str(REPO),
            'IRIS_EYE_CHOICE': str(self.choice),
            'IRIS_EYE_STOPS': f'{self.disable}:{self.eye_disable}',
            'IRIS_AGENT_AUDIT': str(self.audit),
            'IRIS_NRP_SOCKET': str(self.dir / 'missing.sock'),
        })
        self.audit.write_text(json.dumps({'event': 'backend', 'kind': 'nexus', 'model': 'qwen3.8-27b'}) + '\n')
        tool = str(REPO / 'iris' / 'eye' / 'iris_eye_tool.py')

        def run_tool(payload):
            p = subprocess.run([sys.executable, tool], input=json.dumps(payload), capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            return json.loads(p.stdout)

        s0 = run_tool({'action': 'show'})
        self.assertEqual(s0['eye'], 'closed')
        s1 = run_tool({'action': 'open', 'minutes': 30})
        self.assertEqual(s1['every_minutes'], 10)
        self.assertTrue(self.choice.exists())
        s2 = run_tool({'action': 'close'})
        self.assertEqual(s2['eye'], 'closed')
        self.assertFalse(self.choice.exists())

    def test_patterns_merge_and_remove_cleanly(self):
        live = self.dir / 'live_patterns.json'
        added = self.dir / 'added.json'
        live.write_text(json.dumps({'version': 1, 'store': [{'id': 'existing-1', 'match': {'sense': 'iris_esp'}}], 'archive': []}))
        merge_script = str(REPO / 'rose' / 'autonomy' / 'merge_patterns.py')
        new_pat = str(REPO / 'iris' / 'eye' / 'patterns.json')
        subprocess.run([sys.executable, merge_script, 'add', new_pat, str(live), str(added)], check=True, capture_output=True)
        ids = json.loads(added.read_text())
        self.assertEqual(ids, ['iris-eye-seen', 'iris-eye-rests'])
        data = json.loads(live.read_text())
        self.assertEqual([p['id'] for p in data['store']], ['existing-1', 'iris-eye-seen', 'iris-eye-rests'])
        subprocess.run([sys.executable, merge_script, 'remove', str(added), str(live)], check=True, capture_output=True)
        data2 = json.loads(live.read_text())
        self.assertEqual([p['id'] for p in data2['store']], ['existing-1'])


if __name__ == '__main__':
    unittest.main()
