#!/usr/bin/env python3
"""Rehearsal of R23: the real packet.sh against a pretend Syra in a throwaway folder. The host it would call does not exist."""
import json
import os
from pathlib import Path
import re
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
# the radio senses are not switched on, as on Syra today
SYSTEMCTL = '''#!/bin/bash
echo "$2 ${@: -1}" >> "$LOG"
case "$2" in is-active) case "$*" in *-q*) ;; *) echo active;; esac;; is-enabled) exit 1;; restart) if [ "${FAIL:-}" = "$3" ]; then exit 1; fi;; esac
'''


def main():
    with tempfile.TemporaryDirectory(prefix='rose-r23-') as folder:
        w = Path(folder)
        tools, home, stubs = w / 'rose_tools', w / 'home', w / 'stubs'
        config = home / '.config/rose-chat'
        for path in (tools / 'chatbot/.venv/bin', tools / 'autonomy', tools / 'calls', config, stubs, w / 'run'):
            path.mkdir(parents=True)
        (tools / 'chatbot/.venv/bin/python').symlink_to(sys.executable)
        git = lambda *a: subprocess.run(['git', '-C', str(ROOT), *a], check=True, capture_output=True).stdout
        for name in git('ls-tree', '--name-only', OLD, 'rose/chatbot/', 'rose/autonomy/').decode().split():
            if name.endswith('.py'):
                (tools / name.removeprefix('rose/')).write_bytes(git('show', f'{OLD}:{name}'))
        places = [('/noobia/rose_tools', str(tools)), ('/home/rose', str(home)), ('/run/user/1000', str(w / 'run'))]
        for name, text in (('ssh', SSH.format(places=places, home=str(home))), ('systemctl', SYSTEMCTL), ('hostname', '#!/bin/sh\necho syra\n')):
            (stubs / name).write_text(text)
            (stubs / name).chmod(0o755)
        (config / 'settings.json').write_text('{"mic_enabled": false}')
        pause, log = config / 'autonomy.disable', w / 'log'
        pause.touch()

        class Chat(socketserver.StreamRequestHandler):
            def handle(self):
                self.rfile.readline()
                self.wfile.write((json.dumps({'busy': False, 'open': 0, 'autonomy_paused': True}) + '\n').encode())
        chat = socketserver.ThreadingUnixStreamServer(str(w / 'run/rose-chat.sock'), Chat)
        threading.Thread(target=chat.serve_forever, daemon=True).start()

        def packet(word, **extra):
            log.write_text('')
            done = subprocess.run([str(HERE / 'packet.sh'), word], capture_output=True, text=True, timeout=60,
                                  env={**os.environ, 'PATH': f'{stubs}:{os.environ["PATH"]}', 'NOOBIA': str(ROOT), 'LOG': str(log),
                                       'ROSE_SSH_HOST': 'rehearsal.invalid', **extra})
            packet.said = done.stdout + done.stderr
            return done.returncode == 0

        def files():
            return {p.relative_to(tools): p.read_bytes() for p in tools.rglob('*') if p.is_file() and '__pycache__' not in p.parts}

        def ok(what, good):
            print('OK' if good else 'WRONG', what)
            if not good:
                sys.exit(packet.said + log.read_text())

        def ask(**request):
            done = subprocess.run([sys.executable, str(tools / 'autonomy/sense_choice.py')], input=json.dumps(request), capture_output=True, text=True,
                                  env={**os.environ, 'HOME': str(home), 'PATH': f'{stubs}:{os.environ["PATH"]}', 'LOG': str(log)})
            return json.loads(done.stdout)

        before = files()
        for service in ('rose-senses', 'rose-chat'):
            ok(f'{service} does not start: everything is put back', not packet('install', FAIL=service) and files() == before)
        pause.unlink()
        ok('install refuses without the pause', not packet('install') and files() == before)
        pause.touch()
        ok('install restarts her senses and her chat', packet('install') and 'restart rose-senses' in log.read_text() and 'restart rose-chat' in log.read_text())
        ok('the radio senses are not started by it', 'restart rose-radio-senses' not in log.read_text())
        ok('verify', packet('verify') and 'rose_senses answers: True senses: 9' in packet.said)
        ok('she closes one', ask(action='close', sense='body')['senses']['body'].startswith('closed by you'))
        ok('no rollback while one is closed by her', not packet('rollback') and 'she has closed a sense' in packet.said and files() != before)
        (config / 'senses.json').write_text('{"clo')
        choice = config / 'senses.json'
        ok('nor while her choice cannot be read', not packet('rollback') and files() != before)
        choice.unlink()
        ok('nor when it is lost', not packet('rollback') and 'is lost' in packet.said and files() != before)
        ok('she can choose again after a loss', 'Every sense counts as closed' in ask(action='show')['note'])
        for name in list(ask(action='show')['senses']):
            ask(action='open', sense=name)
        ok('rollback', packet('rollback') and files() == before and pause.exists())
        chat.shutdown()


if __name__ == '__main__':
    main()
