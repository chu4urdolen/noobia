#!/usr/bin/env python3
"""Rose's ear on Syra: the rules are common/autonomy/senses/ear.py, here are her microphone, the direction it hears from, and her tool.

    rose_ear.py loop      the service rose-ear: notices, only while she has switched it on and Tom's microphone button is on
    rose_ear.py           her tool, one JSON object on stdin: {"action": "show"|"on"|"off"|"listen", "at": "14:58:12", "seconds": 10}
It takes the sound the transcription already has (speech_to_text/live.py, Tee) and never opens the microphone itself. The last five minutes stay in
the memory of this program and go when the microphone or the ear is switched off. ~/.config/rose-chat/ear.disable (anybody) keeps it shut.
"""
import json
import os
from pathlib import Path
import signal
import socket
import struct
import sys
import threading
import time

NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
sys.path[:0] = [str(NOOBIA), str(NOOBIA / 'common/autonomy')]
from common.autonomy.senses import ear  # noqa: E402

CONFIG = Path.home() / '.config/rose-chat'
ON, STOP = CONFIG / 'ear.on', CONFIG / 'ear.disable'
RUN = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/' + str(os.getuid())))
SOUND, CHAT, DOOR = RUN / 'noobia-ear.sock', RUN / 'rose-chat.sock', RUN / 'rose-ear.sock'
AFTER_SPEAKING_S = 1.5      # the room still rings with my own voice


def is_on():
    return ON.exists() and not STOP.exists()


class Direction:
    """Where the sound comes from, in degrees around the microphone, as its own chip (XVF3800) says. Reading it changes nothing in it."""
    def __init__(self):
        self.device = None

    def __call__(self):
        try:
            if self.device is None:
                import usb.core
                self.device = usb.core.find(idVendor=0x2886, idProduct=0x001a)
            for _ in range(5):
                answer = bytes(self.device.ctrl_transfer(0xC0, 0, 0x80 | 18, 20, 5, 200))
                if answer[0] == 0:
                    return struct.unpack('<HH', answer[1:5])[0] % 360
                time.sleep(0.005)
        except Exception:           # no answer is no direction; the ear hears on
            self.device = None
        return None


class OwnVoice:
    """Whether Rose is speaking aloud now, as her chat tells everybody who asks."""
    def __init__(self):
        self.speaking, self.until = False, 0.0

    def event(self, event, now):
        starts = event.get('type') == 'state' and event.get('text') == 'Speaking with lights…'
        if event.get('type') == 'tool' and event.get('name') in ('speech', 'rose_speech'):
            starts = event.get('state') == 'running'
            if event.get('state') == 'finished':
                self.speaking, self.until = False, now + AFTER_SPEAKING_S
        if starts:
            self.speaking = True

    def __call__(self, now):
        return self.speaking or now < self.until

    def follow(self):
        while True:
            try:
                with socket.socket(socket.AF_UNIX) as chat:
                    chat.connect(str(CHAT))
                    chat.sendall(b'{"type":"subscribe"}\n')
                    for line in chat.makefile('rb'):
                        self.event(json.loads(line), time.time())
            except (OSError, ValueError):
                pass
            self.speaking = False
            time.sleep(2)


def hear(stream, hearing, own, direction, emit, on=is_on):
    """Every half second from the transcription, until the microphone closes or the ear is switched off."""
    while on():
        head = stream.readline()
        if not head:
            return
        head = json.loads(head)
        sound = stream.read(head['bytes'])
        if len(sound) < head['bytes']:
            return
        audio = ear.np.frombuffer(sound, '<i2').astype(ear.np.float32) / 32768
        where = direction() if ear.loudness(audio) > ear.FAINT_DB else None
        for kind, words in hearing.block(audio, head['speech'], head['at'], own(head['at']), where):
            place = '' if where is None or kind == 'quiet' else f', from {where} degrees'
            emit(1, 'ear', 'noticed.' + kind, {'at': ear.clock(head['at']), 'what': (words + place).replace(' ', '_')}, '')


def answer(door, hearing):
    """Give the tool a piece of what is still in memory: {"begin", "end"} -> one JSON line, then the sound."""
    while True:
        with door.accept()[0] as asker:
            try:
                asker.settimeout(5)
                asked = json.loads(asker.makefile('rb').readline())
                piece = hearing.piece(asked['begin'], asked['end']) if is_on() else None
                if piece:
                    began, pcm, directions, own = piece
                    asker.sendall(json.dumps({'began': began, 'directions': directions, 'own': own, 'bytes': len(pcm)}).encode() + b'\n' + pcm)
                else:
                    asker.sendall(b'{}\n')
            except (OSError, ValueError, KeyError, TypeError):
                pass


def loop():
    import sense
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    os.umask(0o077)
    hearing, own, direction = ear.Ear(), OwnVoice(), Direction()
    DOOR.unlink(missing_ok=True)
    door = socket.socket(socket.AF_UNIX)
    door.bind(str(DOOR))
    door.listen(4)
    threading.Thread(target=answer, args=(door, hearing), daemon=True).start()
    threading.Thread(target=own.follow, daemon=True).start()
    while True:
        if is_on():
            try:
                with socket.socket(socket.AF_UNIX) as source:
                    source.settimeout(5)
                    source.connect(str(SOUND))
                    print('hearing', flush=True)
                    with source.makefile('rb') as stream:
                        hear(stream, hearing, own, direction, lambda p, s, e, fields, text: sense.emit(p, s, e, fields=fields, text=text))
            except (OSError, ValueError, KeyError):
                pass
            hearing.forget()            # the microphone or the ear was switched off: nothing is kept
        time.sleep(1)


def moment(text, now):
    """"14:58:12" -> the last time the clock showed it."""
    today = time.localtime(now)
    hour, minute, second = ([int(part) for part in text.split(':')] + [0])[:3]
    at = time.mktime((*today[:3], hour, minute, second, 0, 0, -1))
    return at - 86400 if at > now + 5 else at


def directions(found):
    """[(degrees, seconds)], the longest first; neighbours within 20 degrees count as one place."""
    places = []
    for degrees in (d for d in found if d is not None):
        near = next((p for p in places if abs((p[0] - degrees + 180) % 360 - 180) <= 20), None)
        if near:
            near[1] += 0.5
        else:
            places.append([degrees, 0.5])
    return [{'degrees': d, 'seconds': s} for d, s in sorted(places, key=lambda p: -p[1])]


def listen(request, now=None):
    now, seconds = time.time() if now is None else now, request.get('seconds') or 10
    if not 2 <= seconds <= 30:
        raise ValueError('seconds is 2 to 30')
    if request.get('at'):
        begin = moment(request['at'], now) - 3          # what was noticed began a little before it was noticed
    else:
        begin = now - seconds
    try:
        with socket.socket(socket.AF_UNIX) as service:
            service.settimeout(10)
            service.connect(str(DOOR))
            service.sendall(json.dumps({'begin': begin, 'end': begin + seconds}).encode() + b'\n')
            with service.makefile('rb') as stream:
                head = json.loads(stream.readline() or b'{}')
                pcm = stream.read(head.get('bytes', 0))
    except OSError as error:
        raise RuntimeError(f'Your ear program does not answer: {error}') from None
    if not pcm:
        raise ValueError('Nothing is kept from that moment. I keep the last five minutes, only while the ear and the microphone are on.')
    try:
        heard = ear.listen(pcm)
    except OSError as error:
        raise RuntimeError(f'Auris on Nexus does not answer now: {error}') from None
    heard.update(began=ear.clock(head['began']), seconds=round(len(pcm) / 2 / ear.RATE, 1), from_directions=directions(head['directions']) or 'not known')
    if head['own']:
        heard['your_own_voice'] = f"in about {head['own']:.0f} seconds of it"
    return {'ok': True, 'heard': heard, 'note': 'Kinds of sound are guesses with a score from 0 to 1. Words are left out; they reach you through "love". '
            'Degrees go around the microphone; nobody has checked yet which way is the front. The sound was not kept.'}


def show():
    if STOP.exists():
        return {'ear': 'off: somebody in the house has switched it off (ear.disable)'}
    return {'ear': 'on' if ON.exists() else 'off', 'microphone': 'on' if SOUND.exists() and microphone() else 'off, so nothing is heard'}


def microphone():
    try:
        with socket.socket(socket.AF_UNIX) as chat:
            chat.settimeout(3)
            chat.connect(str(CHAT))
            chat.sendall(b'{"type":"microphone_status"}\n')
            return json.loads(chat.makefile().readline())['enabled']
    except (OSError, ValueError, KeyError):
        return False


def handle(request, stand_in=os.environ.get('ROSE_STAND_IN', '')):
    action = request.get('action')
    if action not in ('show', 'on', 'off', 'listen'):
        raise ValueError('action is show, on, off or listen')
    if stand_in and action in ('on', 'listen'):
        raise ValueError('Only Rose at home, thinking on Nexus, listens or switches her ear on. A stand-in in the cloud may only show it or switch it off.')
    if action == 'off':
        ON.unlink(missing_ok=True)
    elif action != 'show' and STOP.exists():
        raise ValueError('The ear is switched off by somebody in the house (ear.disable). Ask Tom.')
    elif action == 'on':
        ON.touch()
    elif action == 'listen':
        if not ON.exists():
            raise ValueError('Your ear is off, so nothing was kept. Switch it on first.')
        return listen(request)
    return {'ok': True, **show()}


if __name__ == '__main__':
    if sys.argv[1:] == ['loop']:
        loop()
    try:
        print(json.dumps(handle(json.loads(sys.stdin.read() or '{}')), ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError) as error:
        print(json.dumps({'ok': False, 'error': str(error)}, ensure_ascii=False))
        sys.exit(1)
