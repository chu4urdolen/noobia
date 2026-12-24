"""Rose's voice as it really runs: her program and her worker, with a slow voice engine, a slow lamp and a player that keeps real time."""
import http.server
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent
PIPER = '''#!/usr/bin/env python3
import array, math, os, sys, time, wave
sys.stdin.read()
time.sleep(float(os.environ.get('FAKE_SLEEP', '0.3')))
out = wave.open(sys.argv[sys.argv.index('--output_file') + 1], 'wb')
out.setnchannels(1); out.setsampwidth(2); out.setframerate(22050)
out.writeframes(array.array('h', [int(9000 * math.sin(i / 9)) for i in range(int(22050 * 1.5))]).tobytes()); out.close()
'''
PLAYER = '''#!/usr/bin/env python3
import os, sys, time
begun, count = time.time(), 0
with open(os.environ['FAKE_SOUND'], 'ab') as out:
    out.write(b'START')
    while block := os.read(0, 2205):
        out.write(block); count += len(block)
        time.sleep(max(0, begun + count / 44100 - time.time()))
'''
TEXT = 'One is here. Two is here. Three is here. Four is here. Five is here.'


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


@unittest.skipUnless(shutil.which('cc') and shutil.which('make') and shutil.which('sox'), 'needs a C compiler and sox')
class VoiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = set(Path('/tmp').glob('rose-worker-*'))
        cls.folder = tempfile.TemporaryDirectory()
        cls.root = Path(cls.folder.name)
        for name in ('rose-voice', 'rose-voice-worker'):
            rule = subprocess.run(['make', '-Bn', name], cwd=HERE, check=True, capture_output=True, text=True).stdout
            subprocess.run(rule.replace(f'-o {name} ', f'-o {cls.root / name} '), shell=True, cwd=HERE, check=True)
        for name, text in (('piper', PIPER), ('pw-cat', PLAYER)):
            (cls.root / name).write_text(text)
            (cls.root / name).chmod(0o755)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()
        for left in set(Path('/tmp').glob('rose-worker-*')) - cls.before:      # of the workers killed here
            left.unlink(missing_ok=True)

    def setUp(self):
        self.own = Path(tempfile.mkdtemp(dir=self.root))
        self.contacts = []
        self.env = {'PATH': f'{self.root}:/usr/bin:/bin', 'HOME': str(self.own), 'ROSE_PIPER_BIN': str(self.root / 'piper'),
                    'ROSE_SOX_BIN': shutil.which('sox'), 'FAKE_SOUND': str(self.own / 'sound'), 'ROSE_NAME': 'Rose', 'ROSE_VOICE_TMP': str(self.own),
                    'ROSE_CONTACTS_FILE': str(self.own / 'contacts.json'), 'ROSE_HUE_LOCK': str(self.own / 'hue.lock')}

    def worker(self, name, sleep='0.3', **more):
        port = free_port()
        while port < 2000 or port > 64000:
            port = free_port()
        self.contacts.append({'name': name, 'role': 'ai', 'host': '127.0.0.1', 'port': port - 1000, 'shared_key': 'k' * 64})
        self.book()
        process = subprocess.Popen([str(self.root / 'rose-voice-worker'), '--name', name, '--contacts', self.env['ROSE_CONTACTS_FILE']],
                                   env={**self.env, 'FAKE_SLEEP': sleep, **more}, stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(process.wait)
        self.addCleanup(lambda: process.poll() is None and os.killpg(process.pid, signal.SIGKILL))
        for _ in range(50):
            try:
                socket.create_connection(('127.0.0.1', port), 1).close()
                return process
            except OSError:
                time.sleep(.05)
        self.fail('the worker does not listen')

    def book(self):
        everyone = [{'name': 'Rose', 'role': 'ai', 'host': '127.0.0.1', 'port': 47000, 'shared_key': 'k' * 64}, *self.contacts]
        Path(self.env['ROSE_CONTACTS_FILE']).write_text(json.dumps(everyone))

    def say(self, text=TEXT, **more):
        begun = time.time()
        done = subprocess.run([str(self.root / 'rose-voice'), text], env={**self.env, **more}, capture_output=True, text=True, timeout=50)
        sound = (self.own / 'sound').read_bytes() if (self.own / 'sound').exists() else b''
        self.assertEqual(list(self.own.glob('rose-voice-*')), [])          # nothing is left behind
        return done, sound, time.time() - begun

    def gaps(self, done):
        return [int(gap) for gap in re.findall(r'gap_ms=(\d+)', done.stderr)]

    def test_one_unbroken_sound_from_three_machines(self):
        self.worker('Aria')
        self.worker('Argus', '0.8')
        done, sound, _ = self.say(FAKE_SLEEP='1.0')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(sound.count(b'START'), 1)
        self.assertEqual(self.gaps(done), [0] * 5, done.stderr)
        self.assertGreater(len(sound), 5 * 1.5 * 44100)
        self.assertIn('executor=Aria', done.stderr)

    def test_alone_when_nobody_answers(self):
        self.contacts.append({'name': 'Aria', 'role': 'ai', 'host': '127.0.0.1', 'port': free_port() - 1000, 'shared_key': 'k' * 64})
        self.book()
        done, sound, _ = self.say()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertGreater(len(sound), 5 * 1.5 * 44100)

    def test_a_worker_that_dies_does_not_cut_her_off(self):
        nexus = self.worker('Aria', '0.6')
        threading.Timer(1.0, lambda: os.killpg(nexus.pid, signal.SIGKILL)).start()
        done, sound, _ = self.say(TEXT + ' ' + TEXT)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertGreater(len(sound), 10 * 1.5 * 44100)
        self.assertEqual(len(self.gaps(done)), 10)

    def test_a_slow_machine_is_helped_out(self):
        self.worker('Aria')
        self.worker('Argus', '20')
        done, _, seconds = self.say(FAKE_SLEEP='20')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertLess(seconds, 14, done.stderr)

    def test_a_slow_lamp_never_holds_up_the_voice(self):
        seen = []

        class Lamp(http.server.BaseHTTPRequestHandler):
            def do_PUT(self):
                seen.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                time.sleep(.35)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'[{"success":{}}]')

            def log_message(self, *_):
                pass
        # The program speaks to port 80 of a bridge; a tiny resolver trick is not worth it, so the port is bent in the binary's stead.
        lamp = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Lamp)
        self.addCleanup(lamp.server_close)
        self.addCleanup(lamp.shutdown)
        threading.Thread(target=lamp.serve_forever, daemon=True).start()
        source = (HERE / '../hue/hue_client.c').read_text().replace('"80"', f'"{lamp.server_port}"')
        self.assertIn(str(lamp.server_port), source)
        (self.own / 'hue_client.c').write_text(source)
        rule = subprocess.run(['make', '-Bn', 'rose-voice'], cwd=HERE, check=True, capture_output=True, text=True).stdout
        program = self.own / 'rose-voice'
        subprocess.run(rule.replace('../hue/hue_client.c', str(self.own / 'hue_client.c')).replace('-o rose-voice ', f'-o {program} '),
                       shell=True, cwd=HERE, check=True)
        self.worker('Aria')
        begun = time.time()
        done = subprocess.run([str(program), TEXT], capture_output=True, text=True, timeout=40,
                              env={**self.env, 'ROSE_HUE_ENABLED': '1', 'HUE_BRIDGE_IP': '127.0.0.1', 'HUE_USERNAME': 'x'})
        self.assertEqual(done.returncode, 0, done.stderr)
        sound = (self.own / 'sound').stat().st_size / 44100
        self.assertLess(time.time() - begun, sound + 4, done.stderr)
        self.assertGreater(max(row.get('bri', 0) for row in seen), 200)
        self.assertEqual(seen[-1]['on'], False)
        self.assertFalse((self.own / 'hue.lock').exists())

    def test_a_busy_worker_tells_systemd_it_is_alive(self):
        path = str(self.own / 'notify')
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notify:
            notify.bind(path)
            notify.settimeout(3)
            self.worker('Aria', NOTIFY_SOCKET=path)
            port = self.contacts[-1]['port'] + 1000
            alive, until = 0, time.time() + 7          # more than one idle period, and never idle
            while time.time() < until:
                socket.create_connection(('127.0.0.1', port), 1).close()
                time.sleep(.2)
            notify.setblocking(False)
            try:
                while True:
                    alive += b'WATCHDOG=1' in notify.recv(4096)
            except BlockingIOError:
                pass
            self.assertGreater(alive, 5)


if __name__ == '__main__':
    unittest.main()
