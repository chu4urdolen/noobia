#!/usr/bin/env python3
"""Rose's eye on Syra: the rules are common/autonomy/senses/eye.py, here are her camera, the sign for the room and her tool.

    rose_eye.py loop      the service rose-eye: looks only while she has opened her eye
    rose_eye.py           her tool, one JSON object on stdin: {"action": "show"|"look"|"open"|"close", "minutes": 30, "every_minutes": 1}
No picture touches the disk or the screen. ~/.config/rose-chat/eye.disable (Tom, anybody) keeps the eye shut whatever she chose.
"""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from urllib.request import Request, urlopen

NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
sys.path[:0] = [str(NOOBIA), str(NOOBIA / 'common/autonomy')]
from common.autonomy.senses import eye  # noqa: E402

CONFIG = Path.home() / '.config/rose-chat'
CHOICE, STOP = CONFIG / 'eye.json', CONFIG / 'eye.disable'
LOCK = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/' + str(os.getuid()))) / 'rose-camera.lock'
SERVICE = 'rose-eye'
OCULUS = 'http://192.168.100.106:5056/analyse?profile=auto&source=rose'
CAMERA = ['/usr/bin/rpicam-still', '--camera', '0', '--rotation', '180', '--nopreview', '--timeout', '1500', '--width', '1024',
          '--height', '768', '--quality', '90', '--encoding', 'jpg', '--output', '-']


def look(wait_s=0.0):
    with eye.only_one(LOCK, wait_s):
        taken = subprocess.run(CAMERA, capture_output=True, timeout=20)
    if taken.returncode or not taken.stdout.startswith(b'\xff\xd8'):
        raise RuntimeError((taken.stderr.decode(errors='replace').strip().splitlines() or ['no picture came'])[-1])
    return taken.stdout


class Sign:
    """A small line on the screens while the eye is open. It counts as shown only while its program is alive."""
    def __init__(self, command=(sys.executable, str(Path(__file__).with_name('eye_sign.py')))):
        self.command, self.process = list(command), None

    def __call__(self, on):
        alive = self.process is not None and self.process.poll() is None
        if on and not alive:
            self.process = subprocess.Popen(self.command, stdout=subprocess.PIPE, text=True)
            alive = self.process.stdout.readline().strip() == 'shown'       # it says so, or ends
        elif not on and self.process is not None:
            if alive:
                self.process.terminate()
                try:
                    self.process.wait(5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.process.stdout.close()
            self.process = None
        return bool(on and alive)


def loop():
    import sense
    going, sign = [True], Sign()
    signal.signal(signal.SIGTERM, lambda *_: going.clear())
    watcher = eye.Eye(CHOICE, look, sign, lambda p, s, e, fields, text: sense.emit(p, s, e, fields=fields, text=text), cam='syra', stops=[STOP])
    said = None
    while going:
        state = watcher.step()
        if state != said and state != 'waiting':
            said = state
            print(state, flush=True)            # what happened, never what was seen
        time.sleep(1)
    sign(False)


def describe(picture):
    with urlopen(Request(OCULUS, data=picture, headers={'Content-Type': 'image/jpeg'}, method='POST'), timeout=75) as answer:
        report = json.loads(answer.read())
    return {'things': sorted({d['label'] for d in report['detections']}), 'in_words': (report.get('scene_description') or {}).get('caption')}


def show():
    choice, now = eye.opened(CHOICE, [STOP]), time.time()
    running = subprocess.run(['systemctl', '--user', 'is-active', '-q', SERVICE], timeout=10).returncode == 0
    if STOP.exists():
        return {'eye': 'closed: somebody in the house has switched it off (eye.disable)'}
    if not choice:
        return {'eye': 'closed'}
    return {'eye': 'open' if running else 'open, but its program is not running, so nothing is looked at',
            'minutes_left': round((choice['until'] - now) / 60), 'a_look_every_minutes': choice['every_s'] // 60}


def handle(request, stand_in=os.environ.get('ROSE_STAND_IN', '')):
    action = request.get('action')
    if action not in ('show', 'look', 'open', 'close'):
        raise ValueError('action is show, look, open or close')
    if stand_in and action in ('look', 'open'):
        raise ValueError('Only Rose at home, thinking on Nexus, looks or opens her eye. A stand-in in the cloud may only show or close it.')
    if action == 'close':
        eye.choose(CHOICE, 0)
    elif action != 'show' and STOP.exists():
        raise ValueError('The eye is switched off by somebody in the house (eye.disable). Ask Tom.')
    elif action == 'open':
        eye.choose(CHOICE, request.get('minutes') or 30, request.get('every_minutes') or 1)
    elif action == 'look':
        sign = Sign()
        try:
            if not sign(True):
                raise ValueError('No look: the sign that tells people your eye is open cannot be shown.')
            picture = look(wait_s=15)
            return {'ok': True, 'seen': describe(picture), 'note': 'Described by the vision program on Nexus, which can be wrong. The picture was not kept.'}
        finally:
            sign(False)
    return {'ok': True, **show()}


if __name__ == '__main__':
    if sys.argv[1:] == ['loop']:
        loop()
        sys.exit()
    try:
        print(json.dumps(handle(json.loads(sys.stdin.read() or '{}')), ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, subprocess.SubprocessError) as error:
        print(json.dumps({'ok': False, 'error': str(error)}, ensure_ascii=False))
        sys.exit(1)
