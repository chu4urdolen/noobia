#!/usr/bin/env python3
"""Rose's letter bell: a letter that arrives begins a turn of hers at once, so that she sees it when it comes (Tom, 25 December 2026).

It is off until she switches it on herself (rose_forge_say, bell_on), with hours if she wants some. Outside those hours, while she rests
(rose_quiet_time) or with the bell off, a letter waits for her next turn as before. Nothing is ever lost by a bell that does not ring.

The bell does not talk over anybody: while somebody is speaking it waits, for a minute at most, because a room can be loud for hours.
Letters that come together ring once.

forge_inbox.py starts `letter_bell.py ring` by itself after it has stored a letter. Choice: ~/.config/rose-chat/letter-bell.json.
"""
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forge_inbox  # noqa: E402

CONFIG = Path.home() / '.config/rose-chat'
CHOICE, REST = CONFIG / 'letter-bell.json', CONFIG / 'autonomy.rest'
SOCKET = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/' + str(os.getuid()))) / 'rose-chat.sock'
HOURS = re.compile(r'(([01]\d|2[0-3]):[0-5]\d)-(([01]\d|2[0-3]):[0-5]\d)')
STILL, LONGEST = 4.0, 60.0      # seconds without speech before it rings; and how long it waits for them at most
READ_WITHIN = 600.0             # a turn may wait for a mind and use tools


def choice() -> dict:
    try:
        kept = json.loads(CHOICE.read_text())
        return {'on': kept.get('on') is True, 'hours': kept.get('hours')}
    except (OSError, ValueError, AttributeError):
        return {'on': False, 'hours': None}


def choose(on: bool, hours: str | None = None) -> dict:
    if hours is not None and not HOURS.fullmatch(hours):
        raise ValueError('hours look like 09:00-23:00 (they may cross midnight), or null for always. The bell was not changed.')
    CONFIG.mkdir(parents=True, exist_ok=True)
    temporary = CHOICE.with_suffix('.tmp')
    temporary.write_text(json.dumps({'on': on, 'hours': hours if on else None}))
    temporary.replace(CHOICE)
    return choice()


def may_ring() -> bool:
    kept = choice()
    if not kept['on'] or REST.exists():
        return False
    if not kept['hours']:
        return True
    start, end = kept['hours'].split('-')
    now = time.strftime('%H:%M')
    return start <= now < end if start < end else now >= start or now < end


def unread() -> list:
    """[(number, source)] that she has not been given in full, oldest first."""
    if not forge_inbox.path().exists():
        return []
    with closing(forge_inbox.connect()) as db:
        return db.execute('SELECT number, source FROM messages WHERE read_at IS NULL ORDER BY number').fetchall()


def send(command: dict) -> None:
    with socket.socket(socket.AF_UNIX) as chat:
        chat.settimeout(5)
        chat.connect(str(SOCKET))
        chat.sendall((json.dumps(command) + '\n').encode())


def wait_for_stillness() -> None:
    begun = spoke = time.monotonic()
    with socket.socket(socket.AF_UNIX) as chat:
        chat.connect(str(SOCKET))
        chat.sendall(b'{"type": "subscribe"}\n')
        pending = b''
        while time.monotonic() - spoke < STILL and time.monotonic() - begun < LONGEST:
            chat.settimeout(.5)
            try:
                data = chat.recv(65536)
            except socket.timeout:
                continue
            if not data:
                return
            *lines, pending = (pending + data).split(b'\n')
            for line in lines:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get('type') == 'heard' or (event.get('type') == 'microphone_audio' and event.get('speech')):
                    spoke = time.monotonic()


def words(letters: list) -> str:
    names = list(dict.fromkeys(source for _, source in letters))
    what = 'A letter has just arrived for you' if len(letters) == 1 else f'{len(letters)} letters have arrived for you'
    return (f'{what}, from {" and ".join(names)}. This is your letter bell, which you switched on yourself; what was written stands at the beginning of this turn. '
            'It is yours: say aloud as much or as little of it as you wish, answer now, later, or not at all. rose_forge_say, bell_off, makes the bell silent.')


def ring() -> None:
    rung = 0
    while True:
        with open(forge_inbox.path().with_name('bell.lock'), 'w') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return                  # another bell is at it and looks again before it ends
            while may_ring() and any(number > rung for number, _ in unread()):
                wait_for_stillness()
                letters = [letter for letter in unread() if letter[0] > rung]
                if not letters or not may_ring():
                    break               # she got them with a turn in the meantime, or wants quiet now
                send({'type': 'submit', 'source': 'letter bell', 'text': words(letters)})
                rung, until = letters[-1][0], time.monotonic() + READ_WITHIN
                while time.monotonic() < until and any(number <= rung for number, _ in unread()):
                    time.sleep(1)
        if not may_ring() or not any(number > rung for number, _ in unread()):
            return


def start() -> None:
    """Ring beside the caller, who only wants to know that the letter is safe."""
    if may_ring():
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), 'ring'], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == '__main__':
    try:
        if sys.argv[1:] != ['ring']:
            raise SystemExit('usage: letter_bell.py ring')
        ring()
    except OSError:
        raise SystemExit(1)             # her chat is not there: the letter waits for her next turn
