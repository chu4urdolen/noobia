#!/usr/bin/env python3
"""Rehearsal of R27: the real packet.sh against a pretend Syra in a throwaway folder. The host it would call does not exist."""
import json
import os
from pathlib import Path
import re
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OLD = re.search(r'^OLD=(\S+)', (HERE / 'packet.sh').read_text(), re.M).group(1)
SSH = '''#!/usr/bin/env python3
import os, sys
command = sys.argv[-1]
for real, pretend in {places}:
    command = command.replace(real, pretend)
os.environ['HOME'] = {home!r}
os.execvp('bash', ['bash', '-c', command])
'''
SYSTEMCTL = '''#!/bin/bash
echo "$2 ${@: -1}" >> "$LOG"
case "$2" in is-active) echo active;; restart) if [ "${FAIL:-}" = "$3" ]; then exit 1; fi;; esac
'''


def main():
    with tempfile.TemporaryDirectory(prefix='rose-r27-') as folder:
        w = Path(folder)
        noobia, home, stubs = w / 'noobia', w / 'home', w / 'stubs'
        tools, config = noobia / 'rose_tools', home / '.config/rose-chat'
        for path in (tools / 'chatbot/.venv/bin', noobia / 'speech_to_text/.venv/bin', config, stubs, w / 'run'):
            path.mkdir(parents=True)
        git = lambda *a: subprocess.run(['git', '-C', str(ROOT), *a], check=True, capture_output=True).stdout
        for name in git('ls-tree', '--name-only', OLD, 'rose/chatbot/', 'speech_to_text/').decode().split():
            if name.endswith('.py'):
                (noobia / name.replace('rose/', 'rose_tools/')).write_bytes(git('show', f'{OLD}:{name}'))
        for name in ('rose/chatbot/agent.md', 'rose/memory/handoff.py', 'rose/calls/rose_handoff.json'):
            place = noobia / name.replace('rose/', 'rose_tools/')
            place.parent.mkdir(parents=True, exist_ok=True)
            place.write_bytes(git('show', f'{OLD}:{name}'))
        (tools / 'chatbot/.venv/bin/python').symlink_to(sys.executable)
        ears = noobia / 'speech_to_text/.venv/bin/python'
        ears.write_text(f'#!/bin/sh\nexec {ROOT}/speech_to_text/.venv-py314/bin/python "$@"\n')
        ears.chmod(0o755)
        socket.socket(socket.AF_UNIX).bind(str(w / 'run/noobia-speech.sock'))
        places = [('/noobia-speech', '<speech>'), ('/noobia', str(noobia)), ('/home/rose', str(home)), ('/run/user/1000', str(w / 'run')), ('<speech>', '/noobia-speech')]
        for name, text in (('ssh', SSH.format(places=places, home=str(home))), ('systemctl', SYSTEMCTL), ('hostname', '#!/bin/sh\necho syra\n')):
            (stubs / name).write_text(text)
            (stubs / name).chmod(0o755)
        settings = config / 'settings.json'
        settings.write_text('{"mic_enabled": false}')
        pause, log = config / 'autonomy.disable', w / 'log'
        pause.touch()

        class Chat(socketserver.StreamRequestHandler):
            def handle(self):
                self.rfile.readline()
                self.wfile.write((json.dumps({'busy': False, 'open': 0, 'autonomy_paused': True}) + '\n').encode())
        chat = socketserver.ThreadingUnixStreamServer(str(w / 'run/rose-chat.sock'), Chat)
        threading.Thread(target=chat.serve_forever, daemon=True).start()
        env = {**os.environ, 'PATH': f'{stubs}:{os.environ["PATH"]}', 'NOOBIA': str(ROOT), 'LOG': str(log), 'ROSE_SSH_HOST': 'rehearsal.invalid'}
        env.pop('XDG_STATE_HOME', None)

        def packet(word, **extra):
            log.write_text('')
            done = subprocess.run([str(HERE / 'packet.sh'), word], capture_output=True, text=True, timeout=60, env={**env, **extra})
            packet.said = done.stdout + done.stderr
            return done.returncode == 0

        def files():
            return {p.relative_to(noobia): (p.read_bytes(), p.stat().st_mode) for p in noobia.rglob('*') if p.is_file() and '__pycache__' not in p.parts}

        def ok(what, good):
            print('OK' if good else 'WRONG', what)
            if not good:
                sys.exit(packet.said + log.read_text())

        before = files()
        for service in ('rose-chat', 'rose-chat-gui'):
            ok(f'{service} does not start: everything is put back', not packet('install', FAIL=service) and files() == before and 'putting everything back' in packet.said)
        settings.write_text('{"mic_enabled": true}')
        ok('install refuses while the microphone is on', not packet('install') and files() == before)
        settings.write_text('{"mic_enabled": false}')
        pause.unlink()
        ok('install refuses without the pause', not packet('install') and files() == before)
        pause.touch()
        ok('install', packet('install') and 'restart rose-chat' in log.read_text() and pause.exists())
        ok('verify', packet('verify') and 'her answers have no limit' in packet.said)
        ok('a second install is refused', not packet('install'))
        ok('rollback', packet('rollback') and files() == before and pause.exists())
        chat.shutdown()


if __name__ == '__main__':
    main()
