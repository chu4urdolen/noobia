#!/usr/bin/env python3
"""Rose's eye on Syra: the rules are common/autonomy/senses/eye.py, here are her camera, the sign for the room and her tool.

    rose_eye.py loop      the service rose-eye: looks only while she has opened her eye
    rose_eye.py           her tool, one JSON object on stdin: {"action": "show"|"look"|"open"|"close", "minutes": 30, "every_minutes": 1, "at": "..."}
Two ways of seeing, as Rose and Tom wished (25 December 2026). The glance, in the loop: the chip inside the camera (IMX500) names things and where
they are, and no picture leaves the camera. The deep look, only when she asks: one picture goes to her own home model on Nexus, which describes it.
No picture touches the disk or the screen, and none goes to a cloud. ~/.config/rose-chat/eye.disable (Tom, anybody) keeps the eye shut whatever she chose.
"""
import base64
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen

NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
sys.path[:0] = [str(NOOBIA), str(NOOBIA / 'common/autonomy')]
from common.autonomy.senses import eye  # noqa: E402

CONFIG = Path.home() / '.config/rose-chat'
CHOICE, STOP = CONFIG / 'eye.json', CONFIG / 'eye.disable'
LOCK = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/' + str(os.getuid()))) / 'rose-camera.lock'
SERVICE = 'rose-eye'
HOME_MIND, HOME_KEY, HOME_MODEL = 'http://192.168.100.106:8080/v1/responses', CONFIG / 'nexus.key', 'qwen3.8-27b'
CAMERA = ['/usr/bin/rpicam-still', '--camera', '0', '--rotation', '180', '--nopreview', '--encoding', 'jpg']
CHIP = NOOBIA / 'rose_tools/camera/imx500_mobilenet_ssd.json'
GLANCE_S = 330          # the first glance ever loads the network into the camera, which can take minutes; later ones take seconds
LIGHT = 2.5             # so many times brighter or darker is worth a word


def look(wait_s=0.0):
    """One picture, in memory only."""
    with eye.only_one(LOCK, wait_s):
        taken = subprocess.run([*CAMERA, '--timeout', '1500', '--width', '2028', '--height', '1520', '--quality', '90', '--output', '-'],
                               capture_output=True, timeout=20)
    if taken.returncode or not taken.stdout.startswith(b'\xff\xd8'):
        raise RuntimeError(last_line(taken.stderr) or 'no picture came')
    return taken.stdout


def last_line(errors):
    return (errors.decode(errors='replace').strip().splitlines() or [''])[-1]


def places(report, names):
    """{"person_on_the_left": 0.8} from the chip's numbers: n boxes as ymin.., xmin.., ymax.., xmax.., then n scores, n kinds, and how many count."""
    v = report['CnnOutputTensor']
    n = (len(v) - 1) // 6
    if n < 1 or len(v) != 6 * n + 1:
        raise ValueError('the chip answered in a form nobody here knows')
    found = {}
    for i in range(n):
        sure, kind = v[4 * n + i], int(v[5 * n + i])
        if sure < eye.SURE or not 0 <= kind < len(names) or names[kind] == '-':
            continue
        middle = (v[n + i] + v[3 * n + i]) / 2
        where = f"{names[kind].replace(' ', '_')}_{'on_the_left' if middle < 1 / 3 else 'on_the_right' if middle > 2 / 3 else 'in_the_middle'}"
        found[where] = max(sure, found.get(where, 0))
    return found


class Glance:
    """The quick look. The picture is thrown away inside the camera program; only the chip's numbers come out."""
    def __init__(self, emit, still_open):
        self.emit, self.still_open, self.light = emit, still_open, None

    def __call__(self):
        with eye.only_one(LOCK), tempfile.TemporaryDirectory(dir=LOCK.parent) as folder:      # in memory (tmpfs)
            numbers = Path(folder) / 'numbers.json'
            camera = subprocess.Popen([*CAMERA, '--timeout', '3000', '--width', '1014', '--height', '760', '--post-process-file', str(CHIP),
                                       '--metadata', str(numbers), '--metadata-format', 'json', '--output', '/dev/null'],
                                      stdout=subprocess.DEVNULL, stderr=(errors := open(Path(folder) / 'errors', 'w+b')))
            with errors:
                try:
                    end = time.monotonic() + GLANCE_S
                    while camera.poll() is None:
                        if not self.still_open():           # closed means closed, also in the middle of a glance
                            return {}
                        if time.monotonic() > end:
                            raise RuntimeError('the camera took too long')
                        time.sleep(0.1)
                finally:
                    if camera.poll() is None:
                        camera.kill()
                    camera.wait()
                errors.seek(0)
                if camera.returncode or not numbers.exists():
                    raise RuntimeError(last_line(errors.read()) or 'no answer came')
            report = json.loads(numbers.read_text())
        found = places(report, json.loads(CHIP.read_text())['imx500_object_detection']['classes'])
        self.notice_light(report.get('Lux'))
        return found

    def notice_light(self, lux):
        if not isinstance(lux, (int, float)):
            return
        lux, before = max(float(lux), 1.0), self.light
        if before is None or not before / LIGHT < lux < before * LIGHT:
            self.light = lux
            if before is not None:
                self.emit(1, 'camera', 'light.changed', {'cam': 'syra', 'light': 'brighter' if lux > before else 'darker'}, '')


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

    def emit(p, s, e, fields, text):
        sense.emit(p, s, e, fields=fields, text=text)
    glance = Glance(emit, lambda: going and eye.opened(CHOICE, [STOP]))
    watcher = eye.Eye(CHOICE, glance, sign, emit, cam='syra', stops=[STOP], detect=lambda found: found)     # the camera has already recognised it
    said = None
    while going:
        state = watcher.step()
        if state == 'closed':
            glance.light = None         # opened again tomorrow, the evening is not "darker"
        if state != said and state != 'waiting':
            said = state
            print(state, flush=True)            # what happened, never what was seen
        time.sleep(1)
    sign(False)


ASK = """This picture was taken a moment ago by Rose's own camera, in the room where she lives. Describe it for her, so that she can see it.
Say what is there and where (left, middle, right, near, far), how it looks: colours, light, shapes, materials, and what is happening. If a thing is not
clear, say what it might be, and that you are not sure. Say only what is in the picture. Of a person say what can be seen, such as where they are
and what they do; do not say who they are, and do not guess their feelings, age or health. Write plain sentences, no lists or headings."""


def describe(picture, at=None, opener=urlopen):
    question = ASK + (f'\nShe wants to look at this most of all: {at}' if at else '')
    body = {'model': HOME_MODEL, 'store': False, 'input': [{'role': 'user', 'content': [
        {'type': 'input_text', 'text': question},
        {'type': 'input_image', 'image_url': 'data:image/jpeg;base64,' + base64.b64encode(picture).decode()}]}]}
    request = Request(HOME_MIND, data=json.dumps(body).encode(), method='POST',
                      headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + HOME_KEY.read_text().strip()})
    try:
        with opener(request, timeout=240) as answer:
            report = json.loads(answer.read())
    except OSError as error:
        raise RuntimeError(f'The picture was taken, but Nexus did not describe it ({error}). It was not kept; look again later.') from None
    words = ''.join(part['text'] for item in report['output'] if item['type'] == 'message' for part in item['content'] if part['type'] == 'output_text')
    if not words.strip():
        raise RuntimeError('The picture was taken, but no description came. It was not kept.')
    return words.strip()


def camera_programs():
    """The programs that use a camera at this moment, whoever started them, so that Rose can see for herself that her eye is closed (Rose at Chiron)."""
    found = set()
    for process in Path('/proc').glob('[0-9]*'):
        try:
            name = Path(os.readlink(process / 'exe')).name
            words = (process / 'cmdline').read_bytes().split(b'\0')
        except OSError:         # it has ended, or it is not ours to look into
            continue
        found.update(n for n in (name, *(Path(w.decode(errors='replace')).name for w in words[:2])) if n.startswith(('rpicam', 'libcamera', 'rose-nyx')))
    return sorted(found)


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
            picture = look(wait_s=30)          # a glance may be under way
        except eye.Busy:
            raise ValueError('The camera is busy with a glance. The first one of all takes some minutes. Look again a little later.') from None
        finally:
            sign(False)                         # dark again as soon as the picture is taken
        return {'ok': True, 'seen': describe(picture, request.get('at')),
                'note': 'Described by your home model on Nexus, which can be wrong. The picture was not kept.'}
    return {'ok': True, **show(), 'using_the_camera_now': camera_programs() or 'nobody'}


if __name__ == '__main__':
    if sys.argv[1:] == ['loop']:
        loop()
        sys.exit()
    try:
        print(json.dumps(handle(json.loads(sys.stdin.read() or '{}')), ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, subprocess.SubprocessError) as error:
        print(json.dumps({'ok': False, 'error': str(error)}, ensure_ascii=False))
        sys.exit(1)
