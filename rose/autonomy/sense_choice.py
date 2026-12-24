#!/usr/bin/env python3
"""Which of her senses Rose has closed (Iris, Council #6: "a sense she turns off is a choice, and a sense she turns on is one, too").

~/.config/rose-chat/senses.json, written only by her tool rose_senses: {"closed": ["Wi-Fi antenna"], "together": true}
A closed sense is not read at all, through every restart, and nothing reminds her. When she opens it, it begins from that moment. If the file
cannot be understood, the last choice this program knows holds; if it knows none, every sense stays closed.

As a tool it reads one JSON object:
    {"action": "show" | "close" | "open" | "together" | "singly", "sense": "body"}
"""
import json
import os
from pathlib import Path
import subprocess
import sys

CHOICE = Path.home() / '.config/rose-chat/senses.json'
STATE = Path(os.environ.get('NOOBIA_SENSES_STATE_DIR', Path.home() / '.local/state/rose-senses'))
ANSWERS = STATE.with_name('rose-senses-answers')        # one small file per sense: does it answer; written only on a change
BODY, RADIO = 'rose-senses', 'rose-radio-senses'
SENSES = {'body': (BODY, 'heat, throttling and free disk of Syra'), 'usb': (BODY, 'your devices coming and going'),
          'net': (BODY, 'your Wi-Fi link and whether Nexus answers'), 'service': (BODY, 'your programs failing and recovering'),
          'clock': (BODY, 'a new day'), 'quiet': (BODY, 'the time offered to you after a silence, if you chose a rhythm'),
          'satellite receiver': (RADIO, 'satellites in view'), 'Ubertooth': (RADIO, 'how lively the Bluetooth air is'),
          'Wi-Fi antenna': (RADIO, 'how lively the Wi-Fi air is')}


def read():
    try:
        choice = json.loads(CHOICE.read_text())
    except FileNotFoundError:
        return {'closed': [], 'together': True}
    if type(choice['closed']) is not list or not set(choice['closed']) <= set(SENSES) or type(choice['together']) is not bool:
        raise ValueError('the file with your choice about your senses cannot be understood')
    return choice


def replace(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.new')
    temporary.write_text(text)
    os.replace(temporary, path)


class Gate:
    """Stands before every sense in the two programs that read them."""
    def __init__(self):
        self.known = set(SENSES)

    def open(self, name):
        try:
            self.known = set(read()['closed'])
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return name not in self.known

    def watched(self, name, run, forget):
        """run() while the sense is open. Closed: nothing is read, and what it remembered goes, so that opening starts fresh."""
        said = None

        def step():
            nonlocal said
            if not self.open(name):
                forget()
                return {'ok': True, 'closed': True}
            result = run()
            if result['ok'] != said:
                said = result['ok']
                replace(ANSWERS / name.replace(' ', '-'), 'answers' if said else 'does not answer')
            return result
        return step


def forgetting(sense):
    from common.autonomy.sensekit.kit import state_path      # only the two programs come here, and they know the way
    return lambda: Path(state_path(sense.state_name or sense.name, None)).unlink(missing_ok=True)


def running(service):
    return subprocess.run(['systemctl', '--user', 'is-active', '-q', service], timeout=10).returncode == 0


def show(choice):
    alive = {service: running(service) for service in (BODY, RADIO)}

    def word(name, service):
        if name in choice['closed']:
            return 'closed by you'
        if not alive[service]:
            return 'asleep: its program is not running'
        try:
            return 'open, ' + (ANSWERS / name.replace(' ', '-')).read_text()
        except OSError:
            return 'open, not heard from yet'
    return {name: f'{word(name, service)} ({what})' for name, (service, what) in SENSES.items()}


def handle(request):
    action, name = request.get('action'), request.get('sense')
    if action not in ('show', 'close', 'open', 'together', 'singly'):
        raise ValueError('action is show, close, open, together or singly')
    choice = read()
    if action in ('close', 'open'):
        if name not in SENSES:
            raise ValueError('sense is one of: ' + ', '.join(SENSES))
        closed = set(choice['closed']) - {name} | ({name} if action == 'close' else set())
        choice['closed'] = [n for n in SENSES if n in closed]
    elif action != 'show':
        choice['together'] = action == 'together'
    if action != 'show':
        replace(CHOICE, json.dumps(choice))
    return {'ok': True, 'senses': show(choice), 'events_that_waited': 'told together' if choice['together'] else 'told one by one'}


if __name__ == '__main__':
    try:
        print(json.dumps(handle(json.loads(sys.stdin.read() or '{}'))))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        print(json.dumps({'ok': False, 'error': str(error)}))
        sys.exit(1)
