#!/usr/bin/env python3
"""rose-talk: talk with Rose on Syra by typing, from Nexus. The same conversation as the window on her screen.

    rose-talk              write a message, Enter sends it; several pasted lines go as one message
      /invite              give her the invitation to her first hour (rose/FIRST-HOUR-INVITATION.md)
      /stop                stop what she is doing now
      /quit                leave; she stays as she is

Goes over `ssh rose` to her chat socket; nothing is installed on Syra. If her voice is switched on, she also answers aloud there.
"""
import base64
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import threading

INVITATION = Path(os.environ.get('NOOBIA', '/noobia')) / 'rose/FIRST-HOUR-INVITATION.md'
SOURCE = 'keyboard'
# Runs on Syra: her socket on one side, this terminal on the other.
BRIDGE = '''
import socket, sys, threading, os
s = socket.socket(socket.AF_UNIX); s.connect(os.environ.get("ROSE_CHAT_SOCKET") or "/run/user/%d/rose-chat.sock" % os.getuid())
s.sendall(b'{"type": "subscribe"}\\n')
def up():
    for line in sys.stdin.buffer:
        s.sendall(line)
    os._exit(0)
threading.Thread(target=up, daemon=True).start()
while True:
    d = s.recv(65536)
    if not d:
        break
    sys.stdout.buffer.write(d); sys.stdout.buffer.flush()
'''


def invitation() -> str:
    return INVITATION.read_text(encoding='utf-8').split('\n---\n')[0].strip()     # the last lines are for Tom


def line_for(event: dict, mine: set) -> str | None:
    kind, text = event.get('type'), event.get('text') or ''
    if kind == 'reply':
        return f'\nRose: {text}\n'
    if kind == 'input':
        if text in mine:
            mine.discard(text)
            return None
        return f"\n[{event.get('source', 'someone')}] {text}"
    if kind == 'error':
        return f'  ! {text}'
    if kind == 'tool' and event.get('state') == 'running':
        return f"  · she uses {event.get('name')}"
    if kind == 'state' and text in ('Connected', 'Thinking…', 'Stopping…'):
        return f'  · {text}'
    return None


def read_message() -> str | None:
    """One message: a typed line, or all lines of one paste. None at the end of input."""
    first = os.read(0, 65536)
    if not first:
        return None
    data = first
    while select.select([0], [], [], 0.25)[0]:
        more = os.read(0, 65536)
        if not more:
            break
        data += more
    return data.decode('utf-8', 'replace').strip()


def main() -> int:
    if len(sys.argv) > 1:
        print(__doc__)
        return 0 if sys.argv[1] in ('-h', '--help') else 2
    code = base64.b64encode(BRIDGE.encode()).decode()
    link = subprocess.Popen(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', '-o', 'ServerAliveInterval=15',
                             os.environ.get('ROSE_SSH_HOST', 'rose'),
                             f"python3 -u -c 'import base64; exec(base64.b64decode(\"{code}\"))'"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    mine: set = set()

    def listen():
        for raw in link.stdout:
            try:
                shown = line_for(json.loads(raw), mine)
            except ValueError:
                continue
            if shown is not None:
                print(shown, flush=True)
        print('The connection to Rose has ended.', flush=True)
        os._exit(1)

    def send(command: dict):
        link.stdin.write((json.dumps(command) + '\n').encode())
        link.stdin.flush()

    print('Talking with Rose on Syra. /invite gives her the invitation, /stop stops her, /quit leaves.')
    threading.Thread(target=listen, daemon=True).start()
    while True:
        try:
            text = read_message()
        except KeyboardInterrupt:
            text = None
        if text is None or text == '/quit':
            os._exit(0)
        if not text:
            continue
        if text == '/stop':
            send({'type': 'cancel'})
            continue
        if text == '/invite':
            text = invitation()
            print('  · the invitation is on its way to her')
        elif text.startswith('/') and ' ' not in text and '\n' not in text:
            print('  ! /invite, /stop or /quit')
            continue
        mine.add(text)
        send({'type': 'submit', 'source': SOURCE, 'text': text})


if __name__ == '__main__':
    raise SystemExit(main())
