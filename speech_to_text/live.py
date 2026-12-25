#!/usr/bin/env python3
"""Concurrent, phrase-at-a-time ReSpeaker transcription. No recordings saved."""
import argparse
import collections
import pathlib
import queue
import json
import re
import statistics
import builtins
import os
import signal
import socket
import subprocess
import threading
import time

import numpy as np
from faster_whisper.vad import VadOptions, get_speech_timestamps
from decode_engine import Decoder
from nexus_client import remote_from_config
from transcription_scheduler import Scheduler


def speed_summary(measurements):
    if not measurements:
        return {'phrases': 0}
    audio = sum(row['audio_seconds'] for row in measurements)
    decode = sum(row['decode_seconds'] for row in measurements)
    voice = sum(row['voice_seconds'] for row in measurements)
    words = sum(row['words'] for row in measurements)
    delays = sorted(row['end_to_text_seconds'] for row in measurements)
    return {'phrases': len(measurements), 'words': words,
            'audio_seconds': audio, 'decode_seconds': decode,
            'realtime_factor': decode / audio,
            'words_per_voice_minute': words * 60 / voice if voice else None,
            'median_end_to_text_seconds': statistics.median(delays),
            'p95_end_to_text_seconds': delays[max(0, int(np.ceil(len(delays) * .95)) - 1)]}


RATE = 16000
# After so many seconds of talking without a real pause, a shorter silence between two words is enough. Early on it must be a clear one.
BREATHS = ((60, .3), (25, .6))
LONGEST = 300       # no pause at all for five minutes is a machine or music; only then it is cut, at the quietest place


def breath(audio, least):
    """The middle of the longest silence between words in the last ten seconds, or None. Speech is only ever parted in silence."""
    start = max(0, len(audio) - 10 * RATE)
    spans = get_speech_timestamps(audio[start:], VadOptions(min_speech_duration_ms=100, min_silence_duration_ms=int(least * 1000), speech_pad_ms=0))
    gaps = [(after['start'] - before['end'], (after['start'] + before['end']) // 2) for before, after in zip(spans, spans[1:])]
    gap = max(gaps, default=(0, 0))
    return start + gap[1] if gap[0] >= least * RATE else None


def quietest(audio):
    """The quietest half second of the last five."""
    size = RATE // 2
    return min(range(max(size, len(audio) - 10 * size), len(audio) - size + 1, size), key=lambda i: float(np.mean(audio[i:i + size] ** 2)))


def phrases(blocks, silence_blocks, longest=LONGEST, clock=time.monotonic, heard=lambda audio, speech: None):
    """Half-second blocks in, whole phrases out: (audio, when its last sample came, when its last word came). A phrase ends where the speaker
    pauses, however long it is; after a while a breath is enough, so that a long story is understood while it is still being told."""
    options = VadOptions(min_speech_duration_ms=100, min_silence_duration_ms=100)
    phrase, before, silence, last_voice = np.zeros(0, np.float32), np.zeros(0, np.float32), 0, None
    for audio in blocks:
        speech, now = bool(get_speech_timestamps(audio, options)), clock()
        heard(audio, speech)
        if speech:
            last_voice = now
        if speech or len(phrase):
            phrase = np.concatenate([phrase, audio] if len(phrase) else [before, audio])
            silence = 0 if speech else silence + 1
            if silence >= silence_blocks:
                yield phrase, now, last_voice
                phrase, silence = phrase[:0], 0
            elif len(phrase) >= BREATHS[-1][0] * RATE:
                least = next(silent for talked, silent in BREATHS if len(phrase) >= talked * RATE)
                cut = breath(phrase, least) or (quietest(phrase) if len(phrase) >= longest * RATE else None)
                if cut:
                    ended = now - (len(phrase) - cut) / RATE
                    yield phrase[:cut], ended, min(last_voice, ended)
                    phrase = phrase[cut:]
        before = audio
    if len(phrase):
        yield phrase, clock(), last_voice


class Tee:
    """The same sound for one more program of this user on this machine (the ear: common/autonomy/senses/ear.py), over a private socket and in
    memory only. It never opens the microphone, and it can never slow down or stop the transcription: a listener that is late is let go.
    Each half second: one JSON line {"at", "speech", "bytes"}, then so many bytes of 16 bit mono sound at 16 kHz."""
    def __init__(self, path):
        self.listener, self.server = None, None
        try:
            pathlib.Path(path).unlink(missing_ok=True)
            self.server = socket.socket(socket.AF_UNIX)
            old = os.umask(0o077)
            try:
                self.server.bind(str(path))
            finally:
                os.umask(old)
            self.server.listen(1)
            self.server.setblocking(False)
        except OSError:
            self.server = None

    def send(self, audio, speech):
        if self.server is None:
            return
        try:
            newer = self.server.accept()[0]
            self.let_go()
            self.listener = newer
            self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 18)
        except OSError:
            pass
        if self.listener is None:
            return
        sound = (np.clip(audio, -1, 1) * 32767).astype('<i2').tobytes()
        packet = json.dumps({'at': time.time(), 'speech': speech, 'bytes': len(sound)}).encode() + b'\n' + sound
        try:
            if self.listener.send(packet, socket.MSG_DONTWAIT | socket.MSG_NOSIGNAL) != len(packet):
                self.let_go()
        except OSError:
            self.let_go()

    def let_go(self):
        if self.listener is not None:
            self.listener.close()
            self.listener = None


def main(speed_test=False):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', default='base')
    parser.add_argument('--language', default='en', help='Fixed language code; default: en')
    parser.add_argument('--channel', type=int, choices=[0, 1], default=1)
    parser.add_argument('--device', default='hw:Array,0')
    parser.add_argument('--duration', type=int, default=60 if speed_test else 0, help='Capture seconds; 0 means until Ctrl+C')
    parser.add_argument('--prepare', action='store_true', help='Download/load model without opening microphone')
    parser.add_argument('--json-events', action='store_true', help='Emit newline-delimited JSON for service subscribers')
    parser.add_argument('--nexus-config', type=pathlib.Path,
        default=pathlib.Path.home() / '.config/noobia-speech/nexus.json',
        help='Private preferred Nexus worker configuration; absent means local decoding')
    parser.add_argument('--argus-config', type=pathlib.Path,
        default=pathlib.Path.home() / '.config/noobia-speech/argus.json',
        help='Optional private third worker configuration; absent disables Argus')
    parser.add_argument('--pause-seconds', type=float, default=1, help='Silence before decoding, rounded to half-second blocks')
    if speed_test:
        parser.add_argument('--report', type=pathlib.Path, help='Save metrics and transcripts as JSON to this new file')
    args = parser.parse_args()
    def event(kind, **fields):
        builtins.print(json.dumps({'type': kind, 'timestamp': time.time(), **fields}, ensure_ascii=False), flush=True)

    def print(message='', **kwargs):
        if args.json_events:
            event('status', message=message)
        else:
            builtins.print(message, **kwargs)
    if args.duration < 0:
        parser.error('duration must be nonnegative')
    if not np.isfinite(args.pause_seconds) or not .5 <= args.pause_seconds <= 10:
        parser.error('pause-seconds must be between 0.5 and 10')
    if speed_test and args.report and args.report.exists():
        parser.error('report already exists; choose a new filename')
    silence_blocks = int(np.ceil(args.pause_seconds * 2))
    measurements = []
    interrupted = False
    local = Decoder(args.model, args.language)
    if args.prepare:
        local.prepare()
        print('Model ready. Microphone was not opened.', flush=True)
        return
    remote = remote_from_config(args.nexus_config, args.model, args.language)
    argus = remote_from_config(args.argus_config, args.model, args.language)
    def route_status(worker, sequence):
        if args.json_events:
            event('status', phase='listening', message=f'Transcribing chunk {sequence + 1} on {worker}',
                  executor=worker, chunk_id=sequence)
        else:
            print(f'Transcribing chunk {sequence + 1} on {worker}', flush=True)
    model = Scheduler(local, remote, argus, on_dispatch=route_status)
    if remote is None:
        print(f'Loading {args.model} on CPU (int8)…', flush=True)
        local.prepare()
    else:
        print('Nexus-first transcription; local fallback ready on demand.', flush=True)
    pending = queue.Queue()        # no limit: if the decoders fall behind, what was said waits
    stop = threading.Event()
    errors = []
    command = ['arecord', '-q', '-D', args.device, '-t', 'raw', '-f', 'S16_LE',
               '-r', '16000', '-c', '2']
    if args.duration:
        command += ['-d', str(args.duration)]
    recorder = subprocess.Popen(command, stdout=subprocess.PIPE)
    finishing = threading.Event()

    def finish(*_):
        # Close the microphone now, but still decode what was already said.
        finishing.set()
        recorder.terminate()
    signal.signal(signal.SIGUSR1, finish)

    def blocks():
        while not stop.is_set():
            raw = recorder.stdout.read(32000)  # half a second, stereo
            raw = raw[:len(raw) // 4 * 4]
            if len(raw) < 4096:       # the end, or the last crumb after the microphone closed
                return
            yield np.frombuffer(raw, dtype='<i2').reshape(-1, 2)[:, args.channel].astype(np.float32) / 32768

    ear = Tee(pathlib.Path(os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')) / 'noobia-ear.sock') if args.json_events else None

    def heard(audio, speech):
        if ear:
            ear.send(audio, speech)
        if args.json_events:
            event('audio', level=float(np.sqrt(np.mean(audio * audio))), speech=speech)

    def capture():
        try:
            for phrase in phrases(blocks(), silence_blocks, heard=heard):
                if not stop.is_set():
                    pending.put(phrase)
            if not stop.is_set() and recorder.wait() != 0 and not finishing.is_set():
                raise RuntimeError('Audio capture failed; check device availability.')
        except Exception as exc:
            errors.append(exc)
            stop.set()

    thread = threading.Thread(target=capture, daemon=True)
    print(f'LISTENING — channel {args.channel}; Ctrl+C stops. Audio stays in memory.', flush=True)
    if speed_test:
        print('Read a paragraph aloud, pause, and compare the transcript with what you said.\n'
              'RTF below 1 means decoding is faster than the incoming audio.\n'
              'End→text is approximate: measured from the last voice-positive half-second block.\n'
              'WPM uses recognized words and detected voice time, excluding pauses.', flush=True)
    def emit_transcript(job, decoded, finished):
        audio, captured, last_voice, started = job.audio, job.captured, job.last_voice, job.started
        released = time.monotonic()
        transcript = decoded['text']
        elapsed = finished - started
        if transcript:
            print(f'[{time.strftime("%H:%M:%S")}] {transcript}', flush=True)
            print(f'  ({decoded["language"]}; {len(audio)/16000:.1f}s audio, {elapsed:.2f}s decoding, '
                  f'{time.monotonic()-captured:.2f}s since phrase queued)', flush=True)
        if speed_test or args.json_events:
            spans = get_speech_timestamps(audio, VadOptions(speech_pad_ms=0))
            voice = sum((span['end']-span['start'])/16000 for span in spans)
            # From the first word to the last. The chat uses it to tell Rose's own voice from an answer to her; with the
            # silence around the words counted in, an answer within two seconds looked like an echo and was dropped.
            spoken = (spans[-1]['end'] - spans[0]['start']) / 16000 if spans else len(audio) / 16000
            row = {'text': transcript, 'language': decoded['language'],
                   'executor': decoded['executor'], 'chunk_id': job.sequence,
                   'ordering_seconds': released - finished,
                   'worker_decode_seconds': decoded['worker_decode_seconds'],
                   'audio_seconds': len(audio)/16000, 'voice_seconds': voice,
                   'words': len(re.findall(r"\b\w+(?:['’]\w+)*\b", transcript)),
                   'decode_seconds': elapsed, 'queue_seconds': started-captured,
                   'end_to_text_seconds': released-(last_voice or captured)}
            measurements.append(row)
            if args.json_events:
                # When each sentence was said, by the wall clock: so the chat can leave out exactly what was Rose's own voice.
                began = time.time() - (time.monotonic() - captured) - len(audio) / RATE
                event('transcript', **{**row, 'audio_seconds': spoken}, segments=[
                    [began + start, began + end, text] for start, end, text in decoded.get('segments', [])])
            rtf = elapsed/row['audio_seconds']
            wpm = f"{row['words']*60/voice:.0f}" if voice else 'n/a'
            print(f"  SPEED: RTF {rtf:.3f} ({1/rtf:.1f}× realtime); "
                  f"end→text ≈{row['end_to_text_seconds']:.2f}s; queue {row['queue_seconds']:.2f}s; "
                  f"speaking ≈{wpm} WPM", flush=True)
    thread.start()
    try:
        while thread.is_alive() or not pending.empty() or model.busy:
            if errors:
                raise RuntimeError(f'Capture stopped: {errors[0]}')
            ready = model.pump(pending)
            if not ready:
                time.sleep(.02)
                continue
            for job, decoded, finished in ready:
                emit_transcript(job, decoded, finished)
        if errors:
            raise RuntimeError(f'Capture stopped: {errors[0]}')
    except KeyboardInterrupt:
        interrupted = True
    finally:
        stop.set()
        if recorder.poll() is None:
            recorder.terminate()
        recorder.wait()
        thread.join(timeout=3)
        recorder.stdout.close()
        model.close()
        print('Microphone closed.', flush=True)
        if speed_test:
            summary = speed_summary(measurements)
            print('\nSESSION RESULTS', flush=True)
            if measurements:
                print(f"{summary['phrases']} phrases; {summary['words']} recognized words\n"
                      f"Decoding: {summary['decode_seconds']:.2f}s for {summary['audio_seconds']:.1f}s audio; "
                      f"RTF {summary['realtime_factor']:.3f}\n"
                      f"Approximate end→text: median {summary['median_end_to_text_seconds']:.2f}s; "
                      f"p95 {summary['p95_end_to_text_seconds']:.2f}s", flush=True)
            else:
                print('No speech phrases detected; no speed measurement available.', flush=True)
            if args.report:
                with args.report.open('x') as report:
                    json.dump({'model': args.model, 'channel': args.channel, 'language': args.language,
                               'summary': summary, 'phrases': measurements,
                               'complete': not errors and not interrupted}, report, indent=2, ensure_ascii=False)
                    report.write('\n')
                print(f'Report saved to {args.report}', flush=True)


if __name__ == '__main__':
    main()
