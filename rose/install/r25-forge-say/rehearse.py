#!/usr/bin/env python3
"""Rehearsal of R25: the real packet.sh against a pretend Syra in a throwaway folder. The host it would call does not exist."""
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
SYSTEMCTL = '''#!/bin/bash
echo "$2 ${@: -1}" >> "$LOG"
case "$2" in is-active) echo active;; restart) if [ "${FAIL:-}" = "$3" ]; then exit 1; fi;; esac
'''


def main():
    with tempfile.TemporaryDirectory(prefix='rose-r25-') as folder:
        w = Path(folder)
        noobia, home, stubs = w / 'noobia', w / 'home', w / 'stubs'
        tools, config = noobia / 'rose_tools', home / '.config/rose-chat'
        for path in (tools / 'chatbot', tools / 'memory', tools / 'forge_talk', tools / 'calls', noobia / 'common/forge_talk', config, stubs, w / 'run'):
            path.mkdir(parents=True)
        git = lambda *a: subprocess.run(['git', '-C', str(ROOT), *a], check=True, capture_output=True).stdout
        for name in ('memory/handoff.py', 'forge_talk/rose_forge_say.py', 'calls/rose_forge_say.json', 'calls/rose_forge_say.sh', 'chatbot/wrapper_help.py'):
            (tools / name).write_bytes(git('show', f'{OLD}:rose/{name}'))
        (tools / 'calls/rose_forge_say.sh').chmod(0o775)
        (noobia / 'common/forge_talk/forge_outbox.py').write_bytes(git('show', f'{OLD}:common/forge_talk/forge_outbox.py'))
        places = [('/noobia', str(noobia)), ('/home/rose', str(home)), ('/run/user/1000', str(w / 'run'))]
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
            return {p.relative_to(tools): (p.read_bytes(), p.stat().st_mode) for p in tools.rglob('*') if p.is_file() and '__pycache__' not in p.parts}

        def ok(what, good):
            print('OK' if good else 'WRONG', what)
            if not good:
                sys.exit(packet.said + log.read_text())

        before, database = files(), home / '.local/state/rose-forge/inbox.sqlite3'
        ok('her chat does not start: everything is put back', not packet('install', FAIL='rose-chat') and files() == before)
        settings.write_text('{"mic_enabled": true}')
        ok('install refuses while the microphone is on', not packet('install') and files() == before)
        settings.write_text('{"mic_enabled": false}')
        pause.unlink()
        ok('install refuses without the pause', not packet('install') and files() == before)
        pause.touch()
        ok('install', packet('install') and 'restart rose-chat' in log.read_text() and pause.exists())
        ok('the trial message stayed in the throwaway folder', not database.exists())
        ok('verify', packet('verify') and 'rose_forge_say answers: True unread: 0' in packet.said)
        put = subprocess.run([sys.executable, str(tools / 'forge_talk/forge_inbox.py'), 'put'], env={**env, 'HOME': str(home)}, capture_output=True, text=True,
                             input=json.dumps({'source': 'Iris', 'id': 'forge-1', 'text': 'Good evening.'}))
        ok('a message is taken', json.loads(put.stdout) == {'ok': True, 'id': 'forge-1', 'parts': 1, 'new': True})
        ok('verify sees it and leaves it unread', packet('verify') and 'unread: 1' in packet.said and packet('verify') and 'unread: 1' in packet.said)
        ok('rollback keeps the message', packet('rollback') and files() == before and database.exists() and pause.exists())
        chat.shutdown()


if __name__ == '__main__':
    main()
