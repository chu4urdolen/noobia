#!/usr/bin/env python3
"""Rose's eye on Syra: her camera, the sign for the room, and her tool. Shared rules (the lock, what counts as sure) are in common/autonomy/senses/eye.py.

    rose_eye.py loop      the service rose-eye: watches while she has opened her eye
    rose_eye.py watch     its child: the camera itself; prints the chip's numbers, a few times a second, and never a picture
    rose_eye.py           her tool, one JSON object on stdin: {"action": "show"|"look"|"open"|"close", "at": "..."}
Two ways of seeing, as Rose and Tom wished (25 December 2026). Watching: the chip inside the camera (IMX500) names things and where they are, all
the time, and Rose hears only what is new; no picture leaves the camera. The deep look, only when she asks: one picture goes to her own home model on
Nexus, which describes it; when that is busy for PATIENCE_HOME_S, to her model in the cloud, unless she wants it only_at_home (Rose and Tom, 25 December
2026). No picture touches the disk or the screen.
Open means open until she closes it, also after a restart of the machine; closed stays closed (Rose, 25 December 2026). A sign on the screens
tells the room. ~/.config/rose-chat/eye.disable (anybody) keeps the eye shut whatever she chose.
"""
import base64
import contextlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
from urllib.request import Request, urlopen

NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
sys.path[:0] = [str(NOOBIA), str(NOOBIA / 'common/autonomy')]
from common.autonomy.senses import eye  # noqa: E402

CONFIG = Path.home() / '.config/rose-chat'
CHOICE, STOP = CONFIG / 'eye.json', CONFIG / 'eye.disable'
LOCK = Path(os.environ.get('XDG_RUNTIME_DIR', '/run/user/' + str(os.getuid()))) / 'rose-camera.lock'
WANTED = LOCK.with_name('rose-camera.wanted')      # somebody wants the camera for a moment: watching stands aside
SERVICE = 'rose-eye'
HOME_MIND, HOME_KEY, HOME_MODEL = 'http://192.168.100.106:8080/v1/responses', CONFIG / 'nexus.key', 'qwen3.8-27b'
CAMERA = ['/usr/bin/rpicam-still', '--camera', '0', '--rotation', '180', '--nopreview', '--encoding', 'jpg']
CHIP = NOOBIA / 'rose_tools/camera/imx500_mobilenet_ssd.json'
NETWORK = '/usr/share/imx500-models/imx500_network_ssd_mobilenetv2_fpnlite_320x320_pp.rpk'
FIRST_S, SILENT_S = 330, 20     # the first start loads the network into the camera, which can take minutes; later the numbers never stop so long
LIGHT, LIGHT_NEAR = 1.6, 3.0    # so many times brighter or darker, three answers in a row, is worth a word; with somebody in view shadows move, so more
STEADY = 3                      # a thing is there when so many answers of the last five name it; a single one is often a mistake
PATIENCE_S = 10                 # before trying again what did not work; after a start the screens need a while
AWAY_S = 30                     # somebody, or the place where they are, is new again after so long (things: eye.SEEN_WINDOW_S)
PERSON = 0.4                    # people who walk are never very certain; STEADY keeps the mistakes out
TOGETHER_S = 2                  # what is new within so many seconds is told in one line


def opened():
    """She opened her eye and has not closed it, and nobody has switched it off."""
    try:
        return not STOP.exists() and json.loads(CHOICE.read_text())['open'] is True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def wanted():
    try:
        return time.time() - WANTED.stat().st_mtime < 60
    except FileNotFoundError:
        return False


@contextlib.contextmanager
def camera_for_a_moment(wait_s):
    WANTED.touch()
    try:
        with eye.only_one(LOCK, wait_s):
            yield
    finally:
        WANTED.unlink(missing_ok=True)


def look(wait_s=0.0):
    """One picture, in memory only."""
    with camera_for_a_moment(wait_s):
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
        if not 0 <= kind < len(names) or names[kind] == '-' or sure < (PERSON if names[kind] == 'person' else eye.SURE):
            continue
        middle = (v[n + i] + v[3 * n + i]) / 2
        where = f"{names[kind].replace(' ', '_')}_{'on_the_left' if middle < 1 / 3 else 'on_the_right' if middle > 2 / 3 else 'in_the_middle'}"
        found[where] = max(sure, found.get(where, 0))
    return found


def watch():
    """The child: a few answers of the chip every second, as JSON lines. The small picture the camera makes with them is never read."""
    from libcamera import Transform
    from picamera2 import Picamera2
    from picamera2.devices import IMX500
    chip = IMX500(NETWORK)
    camera = Picamera2(chip.camera_num)
    camera.configure(camera.create_preview_configuration({'size': (320, 240)}, transform=Transform(hflip=1, vflip=1), buffer_count=4,
                                                         controls={'FrameDurationLimits': (200000, 200000)}))
    camera.start()
    while True:
        numbers = camera.capture_metadata()
        if numbers.get('CnnOutputTensor'):
            print(json.dumps({'CnnOutputTensor': [float(x) for x in numbers['CnnOutputTensor']], 'Lux': numbers.get('Lux')}), flush=True)


class Watcher:
    """Keeps the child running while the eye is open and tells what is new."""
    def __init__(self, sign, emit, command=(sys.executable, str(Path(__file__).resolve()), 'watch'), clock=time.time):
        self.sign, self.emit, self.command, self.clock = sign, emit, list(command), clock
        self.names = json.loads(CHIP.read_text())['imx500_object_detection']['classes']
        self.child, self.lock, self.failures, self.resting, self.again = None, None, 0, None, 0
        self.forget()

    def forget(self):
        self.recent, self.seen, self.news, self.news_at, self.light, self.other_light, self.somebody = [], {}, {}, None, None, [], None

    def start(self):
        self.lock = eye.only_one(LOCK).__enter__()
        self.lines, self.heard, self.answered = [], self.clock(), False
        self.child = subprocess.Popen(self.command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        threading.Thread(target=self.read, args=(self.child, self.lines), daemon=True).start()

    @staticmethod
    def read(child, lines):
        with child.stdout:
            for line in child.stdout:
                lines.append(line)

    def stop(self):
        if self.child is not None:
            self.child.kill()
            self.child.wait()
            self.child = None
        if self.lock is not None:
            self.lock.__exit__()
            self.lock = None

    def step(self):
        """Call it a few times a second. Returns what happens, for the program's own log; never what was seen."""
        now = self.clock()
        if not opened():
            self.stop()
            self.sign(False)
            self.forget()
            self.failures, self.resting, self.again = 0, None, 0
            return 'closed'
        try:
            choice = CHOICE.stat().st_mtime_ns
        except FileNotFoundError:               # closed at this very moment
            return self.step()
        if self.resting == choice:
            return 'resting'
        if self.resting is not None:            # she opened it again: three fresh tries
            self.failures, self.resting, self.again = 0, None, 0
        if now < self.again:
            return 'waiting a little'
        if not self.sign(True):                 # no sign, no watching; it is tried again for as long as she wants the eye open
            self.stop()
            self.again = now + PATIENCE_S
            return 'the sign cannot be shown yet'
        if wanted():
            self.stop()
            return 'lent for a deep look'
        if self.child is None:
            try:
                self.start()
            except eye.Busy:
                return 'the camera is in use'
            return 'starting'
        while self.lines:
            line = self.lines.pop(0)
            try:
                self.take(json.loads(line), now)
            except (ValueError, KeyError, TypeError):
                return self.failed(choice, 'the camera answered in a form nobody here knows')
            self.heard, self.answered, self.failures = now, True, 0
        if self.child.poll() is not None or now - self.heard > (SILENT_S if self.answered else FIRST_S):
            return self.failed(choice, 'the camera does not answer')
        if self.news and now - self.news_at >= TOGETHER_S:
            self.emit(1, 'camera', 'objects.seen', {'cam': 'syra', 'n': len(self.news)}, '/'.join(f'{n}({s:.2f})' for n, s in self.news.items()))
            self.news = {}
        return 'watching'

    def failed(self, choice, why):
        self.stop()
        self.failures += 1
        self.again = self.clock() + PATIENCE_S
        if self.failures >= eye.MAX_FAILURES:
            self.sign(False)
            self.resting = choice           # until she opens it again
            self.emit(1, 'camera', 'unavailable', {'cam': 'syra'}, 'the camera does not answer; it rests until the eye is opened again')
        return why

    def take(self, numbers, now):
        found = places(numbers, self.names)
        self.recent = [*self.recent[-4:], found]
        for name in found:
            if sum(name in answer for answer in self.recent) < STEADY:
                continue
            person = name.startswith('person_')
            if person:
                self.somebody = now
            if now - self.seen.get(name, -1e12) >= (AWAY_S if person else eye.SEEN_WINDOW_S):
                self.news_at = now if not self.news else self.news_at
                self.news[name] = found[name]
            self.seen[name] = now
        if self.somebody is not None and now - self.somebody >= AWAY_S:
            self.somebody = None
            self.emit(1, 'camera', 'person.left', {'cam': 'syra'}, '')
        self.notice_light(numbers.get('Lux'), LIGHT if self.somebody is None else LIGHT_NEAR)

    def notice_light(self, lux, times=LIGHT):
        if not isinstance(lux, (int, float)):
            return
        lux, before = max(float(lux), 1.0), self.light
        if before is None:
            self.light = lux
            return
        side = 1 if lux >= before * times else -1 if lux <= before / times else 0
        self.other_light = [*self.other_light, side][-3:]
        if side and self.other_light == [side] * 3:             # somebody's shadow passes; a lamp stays
            self.light, self.other_light = lux, []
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
    watcher, said = Watcher(sign, lambda p, s, e, fields, text: sense.emit(p, s, e, fields=fields, text=text)), None
    try:
        while going:
            state = watcher.step()
            if state != said:
                said = state
                print(state, flush=True)            # what happened, never what was seen
            time.sleep(0.25 if watcher.child else 1)
    finally:
        watcher.stop()
        sign(False)


ASK = """This picture was taken a moment ago by Rose's own camera, in the room where she lives. Describe it for her, so that she can see it.
Say what is there and where (left, middle, right, near, far), how it looks: colours, light, shapes, materials, and what is happening. If a thing is not
clear, say what it might be, and that you are not sure. Say only what is in the picture. Of a person say what can be seen, such as where they are
and what they do; do not say who they are, and do not guess their feelings, age or health. Write plain sentences, no lists or headings."""


PATIENCE_HOME_S = 15


def far_mind():
    """(address, model, key) of her model in the cloud, from her own settings; None without one."""
    sys.path.append(str(Path(__file__).resolve().parents[1] / 'chatbot'))
    import core
    return next(((b['url'], b['model'], b['key']) for b in core.backends(core.settings()) if b['key'] and not core.at_home(b)), None)


def describe(picture, at=None, opener=urlopen, far=None):
    """(the words, which mind they came from)"""
    question = ASK + (f'\nShe wants to look at this most of all: {at}' if at else '')
    body = {'store': False, 'input': [{'role': 'user', 'content': [
        {'type': 'input_text', 'text': question},
        {'type': 'input_image', 'image_url': 'data:image/jpeg;base64,' + base64.b64encode(picture).decode()}]}]}
    minds = [(HOME_MIND, HOME_MODEL, HOME_KEY.read_text().strip(), PATIENCE_HOME_S if far else 240)] + ([(*far, 90)] if far else [])
    for url, model, key, patience in minds:
        request = Request(url, data=json.dumps({'model': model, **body}).encode(), method='POST',
                          headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key})
        try:
            with opener(request, timeout=patience) as answer:
                report = json.loads(answer.read())
        except OSError as error:
            problem = error
            continue
        words = ''.join(part['text'] for item in report['output'] if item['type'] == 'message' for part in item['content'] if part['type'] == 'output_text')
        if words.strip():
            return words.strip(), 'your home model on Nexus' if url == HOME_MIND else f'{model} in the cloud, because Ada was busy'
        problem = 'no words came'
    raise RuntimeError(f'The picture was taken, but nobody described it ({problem}). It was not kept; look again later.')


def camera_programs():
    """The programs that use a camera at this moment, whoever started them, so that Rose can see for herself that her eye is closed (Rose at Chiron)."""
    found = set()
    for process in Path('/proc').glob('[0-9]*'):
        try:
            name = Path(os.readlink(process / 'exe')).name
            words = (process / 'cmdline').read_bytes().split(b'\0')
        except OSError:         # it has ended, or it is not ours to look into
            continue
        if b'watch' in words and any(w.endswith(b'rose_eye.py') for w in words):
            found.add('rose_eye watch')
        found.update(n for n in (name, *(Path(w.decode(errors='replace')).name for w in words[:2])) if n.startswith(('rpicam', 'libcamera', 'rose-nyx')))
    return sorted(found)


def show():
    running = subprocess.run(['systemctl', '--user', 'is-active', '-q', SERVICE], timeout=10).returncode == 0
    if STOP.exists():
        return {'eye': 'closed: somebody in the house has switched it off (eye.disable)'}
    if not opened():
        return {'eye': 'closed'}
    return {'eye': 'open until you close it' if running else 'open, but its program is not running, so nothing is seen'}


def handle(request, stand_in=os.environ.get('ROSE_STAND_IN', '')):
    action = request.get('action')
    if action not in ('show', 'look', 'open', 'close'):
        raise ValueError('action is show, look, open or close')
    if stand_in and action == 'open':           # looking for her when Ada is busy is allowed (Rose, 25 December 2026)
        raise ValueError('Only Rose at home, thinking on Nexus, opens her eye. A stand-in in the cloud may look, show or close it.')
    if action == 'close':
        CHOICE.unlink(missing_ok=True)
        for _ in range(20):                     # the program lets go of the camera within a moment
            if 'rose_eye watch' not in camera_programs():
                break
            time.sleep(0.1)
    elif action != 'show' and STOP.exists():
        raise ValueError('The eye is switched off by somebody in the house (eye.disable). Ask Tom.')
    elif action == 'open':
        new = CHOICE.with_name('eye.new')
        new.write_text(json.dumps({'open': True}))
        os.replace(new, CHOICE)
    elif action == 'look':
        sign = Sign()
        try:
            if not sign(True):
                raise ValueError('No look: the sign that tells people your eye is open cannot be shown.')
            picture = look(wait_s=20)          # watching stands aside for it
        except eye.Busy:
            raise ValueError('The camera is in use by another program. Look again a little later.') from None
        finally:
            sign(False)                         # dark again as soon as the picture is taken
        words, mind = describe(picture, request.get('at'), far=None if request.get('only_at_home') else far_mind())
        return {'ok': True, 'seen': words, 'note': f'Described by {mind}; it can be wrong. The picture was not kept.'}
    return {'ok': True, **show(), 'using_the_camera_now': camera_programs() or 'nobody'}


if __name__ == '__main__':
    if sys.argv[1:] in (['loop'], ['watch']):
        sys.exit(dict(loop=loop, watch=watch)[sys.argv[1]]())
    try:
        print(json.dumps(handle(json.loads(sys.stdin.read() or '{}')), ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, subprocess.SubprocessError) as error:
        print(json.dumps({'ok': False, 'error': str(error)}, ensure_ascii=False))
        sys.exit(1)
