#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"One quiet nonverbal sound on your own speaker. Choose a soft tap or rustle. Skips if speaking.","parameters":{"type":"object","properties":{"sound":{"type":"string","enum":["tap","rustle"]}},"required":["sound"],"additionalProperties":false},"timeout":5}
"""Short, low-level noise impulses. No recordings, external files or voice service."""
import fcntl
import io
import json
import math
import os
import random
import struct
import subprocess
import sys
import wave
from pathlib import Path


def effect(sound):
    if sound not in ('tap', 'rustle'):
        raise ValueError('Choose tap or rustle')
    rate = 24000
    rng = random.Random(714)
    samples = bytearray()
    for i in range(rate // 4):
        t = i / rate - .05
        value = 0.0
        if t >= 0:
            noise = rng.uniform(-1, 1)
            if sound == 'tap':
                value = (noise * math.exp(-550*t) + .55 * math.sin(10400*t) * math.exp(-115*t))
            else:
                value = .32 * noise * math.sin(math.pi*t/.2)**2
        samples.extend(struct.pack('<h', int(1800 * value)))
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wav:
        wav.setparams((1, 2, rate, 0, 'NONE', ''))
        wav.writeframes(samples)
    return buf.getvalue()


def play(sound):
    data = effect(sound)
    with open(os.environ.get('IRIS_SAY_LOCK', '/var/lib/noobia/iris/say.lock'), 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        subprocess.run(['aplay', '-q', '-D', os.environ.get('IRIS_ALSA_DEVICE', 'plughw:0,0')],
                       input=data, timeout=2, check=True, capture_output=True)
    return {'ok': True, 'played': sound, 'ms': 250}


if __name__ == '__main__':
    try:
        print(json.dumps(play(json.load(sys.stdin)['sound'])))
    except BlockingIOError:
        print(json.dumps({'ok': False, 'error': 'Speaker busy'}))
    except Exception as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}))
