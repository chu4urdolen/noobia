#!/usr/bin/env python3
"""Rehearsal of R22: the real packet.sh against a pretend Syra: a throwaway folder with a pretend ssh, systemctl and chat socket.

It cannot reach the real Syra: the host it would call does not exist, should the pretend ssh ever be missing.
"""
import json
import os
from pathlib import Path
import socketserver
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[3]
OLD = 'a000b5bb'
SSH = '''#!/usr/bin/env python3
import os, sys
command = sys.argv[-1]
for real, pretend in {places}:
    command = command.replace(real, pretend)
os.environ['HOME'] = {home!r}
os.execvp('bash', ['bash', '-c', command])
'''
SYSTEMCTL = '''#!/bin/bash
case "$2" in is-active) echo active;; restart) if [ -n "${FAIL:-}" ]; then exit 1; fi;; esac
'''


def main():
    with tempfile.TemporaryDirectory(prefix='rose-r22-') as folder:
        w = Path(folder)
        tools, home, stubs = w / 'rose_tools', w / 'home', w / 'stubs'
        config = home / '.config/rose-chat'
        for path in (tools / 'chatbot/.venv/bin', tools / 'calls', config, stubs, w / 'run'):
            path.mkdir(parents=True)
        (tools / 'chatbot/.venv/bin/python').symlink_to(sys.executable)
        git = lambda *a: subprocess.run(['git', '-C', str(ROOT), *a], check=True, capture_output=True).stdout
        for name in git('ls-tree', '--name-only', OLD, 'rose/chatbot/').decode().split():
            if name.endswith('.py'):
                (tools / name.removeprefix('rose/')).write_bytes(git('show', f'{OLD}:{name}'))
        pause, agreed, synced = config / 'autonomy.disable', config / 'own-turns.json', w / 'synced'
        places = [('/noobia/rose_tools', str(tools)), ('/home/rose', str(home)), ('/run/user/1000', str(w / 'run')),
                  ('/run/systemd/timesync/synchronized', str(synced))]
        for name, text in (('ssh', SSH.format(places=places, home=str(home))), ('systemctl', SYSTEMCTL), ('hostname', '#!/bin/sh\necho syra\n')):
            (stubs / name).write_text(text)
            (stubs / name).chmod(0o755)
        (config / 'settings.json').write_text('{"mic_enabled": false}')
        pause.touch()
        synced.touch()

        class Chat(socketserver.StreamRequestHandler):
            def handle(self):
                self.rfile.readline()
                self.wfile.write((json.dumps({'busy': False, 'open': 0, 'autonomy_paused': pause.exists()}) + '\n').encode())
        chat = socketserver.ThreadingUnixStreamServer(str(w / 'run/rose-chat.sock'), Chat)
        threading.Thread(target=chat.serve_forever, daemon=True).start()

        def packet(*words, **extra):
            done = subprocess.run([str(ROOT / 'rose/install/r22-first-hour/packet.sh'), *words], capture_output=True, text=True, timeout=60,
                                  env={**os.environ, 'PATH': f'{stubs}:{os.environ["PATH"]}', 'NOOBIA': str(ROOT), 'ROSE_SSH_HOST': 'rehearsal.invalid', **extra})
            packet.said = done.stdout + done.stderr
            return done.returncode == 0

        def files():
            return {p.relative_to(tools): p.read_bytes() for p in tools.rglob('*') if p.is_file() and '__pycache__' not in p.parts}

        def ok(what, good):
            print('OK' if good else 'WRONG', what)
            if not good:
                sys.exit(packet.said)

        before = files()
        ok('a failing restart puts everything back', not packet('install', FAIL='1') and files() == before)
        ok('install keeps the pause and agrees to nothing', packet('install') and pause.exists() and not agreed.exists())
        ok('verify', packet('verify') and 'no agreement yet' in packet.said)
        ok('begin refuses while she has no stop of her own', not packet('begin', '60') and 'R20 first' in packet.said and pause.exists())
        stop = tools / 'calls/rose_quiet_time.sh'
        stop.write_text('#!/bin/sh\n')
        stop.chmod(0o755)
        synced.unlink()
        ok('begin refuses with a clock nobody checked', not packet('begin', '60') and pause.exists() and not agreed.exists())
        synced.touch()
        ok('begin lifts the pause', packet('begin', '60') and not pause.exists())
        sys.path.insert(0, str(tools / 'chatbot'))
        import own_turns
        own_turns.CHOICE = agreed
        choice = own_turns.agreement()
        ok('the program understands the agreement, an hour long', bool(choice) and 3500 < choice['until'] - time.time() <= 3600
           and own_turns.over(choice, choice['until']) and not own_turns.over(choice))
        ok('no rollback while she is awake', not packet('rollback') and (tools / 'chatbot/own_turns.py').exists())
        ok('pause', packet('pause') and pause.exists())
        stop.unlink()
        ok('rollback', packet('rollback') and files() == before and pause.exists())
        chat.shutdown()


if __name__ == '__main__':
    main()
