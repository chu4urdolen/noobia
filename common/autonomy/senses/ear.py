"""An ear that notices, for any Noob with a microphone (Rose and Tom, 25 December 2026): two levels, as with the eye.

Noticing: Ear.block() gets half a second of sound at a time and says, in a few words, when something changed: a loud sound, a new sound that goes
on, a voice after a long time without one, quiet after talking. It never knows a word of what was said.
Listening: the last KEEP_S seconds stay in memory only, never on a disk. listen() sends one chosen piece to Auris on Nexus, which knows 527 kinds
of sound, and gives back what it was, without the words: what people say reaches a Noob only by the way they chose for it.
"""
from __future__ import annotations

import collections
import io
import json
import os
import threading
import time
from urllib.request import Request, urlopen
import wave

import numpy as np

RATE = 16000
KEEP_S = 300
AURIS = os.environ.get('NOOBIA_AURIS_URL', 'http://192.168.100.106:5054/sound/analyse')
USUAL_S = 60            # what is usual: the middle loudness of the last minute
LOUD_DB, NEW_DB, NEW_S = 15.0, 9.0, 2.0
FAINT_DB = -50.0        # quieter than this is never worth a word
VOICE_GAP_S, TALK_S, QUIET_S = 60.0, 10.0, 30.0
AGAIN_S = dict(loud=20.0, new=60.0, voice=60.0, quiet=60.0)     # the same kind of news not more often than this: nearly at once (Tom, 25 December 2026)


def loudness(audio):
    return 20 * float(np.log10(max(float(np.sqrt(np.mean(np.square(audio, dtype=np.float64)))), 1e-6)))


def height(audio):
    """low, middle or high: where half of the strength of the sound is reached."""
    power = np.abs(np.fft.rfft(audio * np.hanning(len(audio)))) ** 2
    power[:2] = 0
    middle = np.searchsorted(np.cumsum(power), power.sum() / 2) * RATE / len(audio)
    return 'low' if middle < 300 else 'high' if middle > 2000 else 'middle'


class Ear:
    def __init__(self):
        self.lock = threading.Lock()
        self.forget()

    def forget(self):
        with self.lock:
            self.kept = collections.deque()         # (when it ended, 16 bit sound, direction, whether it was the Noob's own voice)
            self.usual = collections.deque(maxlen=USUAL_S * 2)
            self.told, self.new_s, self.voice_at, self.talked, self.started = {}, 0.0, None, 0.0, None

    def block(self, audio, speech, at, own=False, direction=None):
        """What changed, as [(kind, words)]; mostly nothing."""
        seconds = len(audio) / RATE
        with self.lock:
            self.kept.append((at, (np.clip(audio, -1, 1) * 32767).astype('<i2').tobytes(), direction, own))
            while self.kept and self.kept[0][0] < at - KEEP_S:
                self.kept.popleft()
        self.started = at if self.started is None else self.started
        if own:                             # my own voice is no news, and not what is usual in the room
            self.new_s = 0.0
            return []
        news, level = [], loudness(audio)
        usual = float(np.median(self.usual)) if len(self.usual) >= 20 else None
        self.usual.append(level)
        if speech:
            quiet = at - (self.voice_at if self.voice_at is not None else self.started)
            self.talked = seconds + (self.talked if quiet < QUIET_S else 0)
            if quiet >= VOICE_GAP_S:
                news.append(('voice', f'a voice, after {round(quiet / 60)} minute{"s" * (round(quiet / 60) != 1)} without one'))
            self.voice_at, self.new_s = at, 0.0
        elif self.voice_at is not None and self.talked >= TALK_S and at - self.voice_at >= QUIET_S:
            self.talked = 0.0
            news.append(('quiet', 'that nobody has spoken for half a minute, after talking'))
        if usual is not None and not speech and level > FAINT_DB:
            self.new_s = self.new_s + seconds if level >= usual + NEW_DB else 0.0
            if level >= usual + LOUD_DB:
                news.append(('loud', f'a loud, {height(audio)} sound'))
            elif self.new_s >= NEW_S:
                news.append(('new', f'a new, {height(audio)} sound that goes on'))
        elif level <= FAINT_DB:
            self.new_s = 0.0
        news = [(kind, words) for kind, words in news if at - self.told.get(kind, -1e12) >= AGAIN_S[kind]]
        self.told.update({kind: at for kind, _ in news})
        return news

    def piece(self, begin, end):
        """The sound between two moments, as it is still in memory: (first moment, pcm, directions, seconds of my own voice)."""
        with self.lock:
            blocks = [b for b in self.kept if b[0] > begin and b[0] - len(b[1]) / 2 / RATE < end]
        if not blocks:
            return None
        own = sum(len(b[1]) / 2 / RATE for b in blocks if b[3])
        return blocks[0][0] - len(blocks[0][1]) / 2 / RATE, b''.join(b[1] for b in blocks), [b[2] for b in blocks], own


def listen(pcm, url=AURIS, opener=urlopen, timeout=90):
    """What Auris recognises in a piece of sound. Its transcript, if it made one, is dropped here."""
    file = io.BytesIO()
    with wave.open(file, 'wb') as out:
        out.setparams((1, 2, RATE, 0, 'NONE', ''))
        out.writeframes(pcm)
    with opener(Request(url, data=file.getvalue(), headers={'Content-Type': 'audio/wav'}, method='POST'), timeout=timeout) as answer:
        report = json.loads(answer.read())
    sound = report.get('sound') or {}
    kinds = {s['label']: round(s['score'], 2) for s in (report.get('events') or {}).get('all_sounds') or []}
    begins, tones = sound.get('onsets') or {}, sound.get('tones_and_hum') or {}
    curve = [p['rms_dbfs'] for p in (sound.get('loudness_envelope') or {}).get('points') or []]
    return {'kinds_of_sound': kinds or 'nothing Auris is sure of', 'character': sound.get('character'), 'how_many_beginnings': begins.get('count'),
            'they_begin_at_seconds': (begins.get('times_s') or [])[:40], 'clearest_tone_hz': tones.get('dominant_pitch_hz'),
            'hum': tones.get('hum_detected'), 'loudness_every_quarter_second_db': [round(level) for level in curve]}


def clock(at):
    return time.strftime('%H:%M:%S', time.localtime(at))
