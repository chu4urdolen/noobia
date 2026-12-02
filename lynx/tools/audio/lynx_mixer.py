#!/usr/bin/env python3
"""Lynx Userspace Audio Mixer Daemon (lynx-mixer).

Single owner of Lynx's proven ALSA playback device (`hw:0,0` / DL1).
Accepts unlimited concurrent client connections on `/run/lynx/audio_mixer.sock`,
sums their 48 kHz S16_LE stereo PCM streams in 20 ms chunks in userspace, and
feeds one clean mixed stream to `aplay -D hw:0,0`.

Why userspace mixing:
- Lynx's Android-derived MediaTek kernel lacks SysV IPC (so ALSA `dmix` fails
  with ENOSYS) and opening DL2 (`hw:0,2`) concurrently can reset the driver.
- Keeping ONE process owning `hw:0,0` lets Lynx speak, chime, and play
  `music_box` melodies simultaneously with zero `Device or resource busy` errors.

Client protocol:
- Connect to `/run/lynx/audio_mixer.sock` (SOCK_STREAM).
- Send either:
  1. Raw 48000 Hz, 2-channel, S16_LE PCM bytes; OR
  2. A standard RIFF/WAVE file (auto-detected by `b"RIFF"` magic, converted to
     48 kHz stereo S16_LE on the fly).
- Close the socket when finished.
"""

from __future__ import annotations

from array import array
import io
import os
from pathlib import Path
import queue
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import wave

SOCK_PATH = Path(os.environ.get("LYNX_MIXER_SOCK", "/run/lynx/audio_mixer.sock"))
SAMPLE_RATE = 48000
CHANNELS = 2
SAMPLE_WIDTH = 2
FRAME_MS = 20
FRAMES_PER_CHUNK = SAMPLE_RATE * FRAME_MS // 1000  # 960 frames
SAMPLES_PER_CHUNK = FRAMES_PER_CHUNK * CHANNELS    # 1920 int16 samples
BYTES_PER_CHUNK = SAMPLES_PER_CHUNK * SAMPLE_WIDTH # 3840 bytes
IDLE_CLOSE_S = 0.5

MIXER_ON = [
    ("I2S3_CH1 DL1_CH1", "on"),
    ("I2S3_CH2 DL1_CH2", "on"),
    ("I2S3_HD_Mux", "Low_Jitter"),
    ("primary_play_scenario", "on"),
    ("Audio IRQ1 CNT", "1024"),
    ("TFA_CHIP_SELECTOR", "2"),
    ("TFA98XX Profile", "MMI_Test_SpeakerR"),
    ("Speaker_R_Mute_Switch", "Off"),
]

MIXER_OFF = [
    ("Speaker_R_Mute_Switch", "On"),
    ("Speaker_L_Mute_Switch", "On"),
    ("I2S3_CH1 DL1_CH1", "off"),
    ("I2S3_CH2 DL1_CH2", "off"),
    ("primary_play_scenario", "off"),
    ("TFA_CHIP_SELECTOR", "0"),
]


def _amixer(control: str, value: str) -> None:
    try:
        subprocess.run(
            ["amixer", "-c", "0", "cset", f"name={control}", value],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def convert_pcm_to_48k_stereo(raw: bytes, src_rate: int, src_channels: int, src_width: int) -> bytes:
    """Convert S16_LE PCM (mono or stereo, any sample rate) to 48 kHz stereo S16_LE."""
    if src_width != 2 or not raw:
        return b""
    usable = len(raw) - (len(raw) % (src_channels * 2))
    if usable <= 0:
        return b""
    samples = array("h")
    samples.frombytes(raw[:usable])
    if src_channels == 1:
        stereo = array("h", [0]) * (len(samples) * 2)
        stereo[0::2] = samples
        stereo[1::2] = samples
    else:
        stereo = samples

    if src_rate == SAMPLE_RATE or src_rate <= 0:
        return stereo.tobytes()

    src_frames = len(stereo) // 2
    dst_frames = max(1, int(round(src_frames * SAMPLE_RATE / src_rate)))
    out = array("h", [0]) * (dst_frames * 2)
    ratio = (src_frames - 1) / max(1, dst_frames - 1) if src_frames > 1 else 0.0
    for i in range(dst_frames):
        pos = i * ratio
        idx = int(pos)
        frac = pos - idx
        idx2 = min(idx + 1, src_frames - 1)
        l0, r0 = stereo[idx * 2], stereo[idx * 2 + 1]
        l1, r1 = stereo[idx2 * 2], stereo[idx2 * 2 + 1]
        out[i * 2] = int(l0 + (l1 - l0) * frac)
        out[i * 2 + 1] = int(r0 + (r1 - r0) * frac)
    return out.tobytes()


def mix_chunks(chunks: list[bytes]) -> bytes:
    """Sum one or more 3840-byte S16_LE stereo chunks with int16 clamping."""
    if not chunks:
        return b"\x00" * BYTES_PER_CHUNK
    if len(chunks) == 1:
        c = chunks[0]
        return c if len(c) == BYTES_PER_CHUNK else c + b"\x00" * (BYTES_PER_CHUNK - len(c))
    acc = [0] * SAMPLES_PER_CHUNK
    for c in chunks:
        if len(c) < BYTES_PER_CHUNK:
            c = c + b"\x00" * (BYTES_PER_CHUNK - len(c))
        arr = array("h")
        arr.frombytes(c[:BYTES_PER_CHUNK])
        for i, v in enumerate(arr):
            acc[i] += v
    out = array("h", (32767 if v > 32767 else (-32767 if v < -32767 else v) for v in acc))
    return out.tobytes()


class _ClientStream:
    """Per-connection buffered PCM stream (auto-detects RIFF/WAVE or raw 48k stereo PCM)."""

    def __init__(self, conn: socket.socket):
        self.conn = conn
        self.q: queue.Queue[bytes | None] = queue.Queue(maxsize=64)
        self.done = False
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()

    def _enqueue_pcm(self, data: bytes, buf: bytearray) -> None:
        buf.extend(data)
        while len(buf) >= BYTES_PER_CHUNK:
            chunk = bytes(buf[:BYTES_PER_CHUNK])
            del buf[:BYTES_PER_CHUNK]
            self.q.put(chunk)

    def _reader(self) -> None:
        buf = bytearray()
        try:
            self.conn.settimeout(10.0)
            head = self._recv_exact(4)
            if not head:
                return
            if head == b"RIFF":
                # Read entire WAV payload (bounded to 16 MB) and convert cleanly
                chunks = [head]
                total = 4
                while total < 16 * 1024 * 1024:
                    part = self.conn.recv(16384)
                    if not part:
                        break
                    chunks.append(part)
                    total += len(part)
                wav_bytes = b"".join(chunks)
                try:
                    with wave.open(io.BytesIO(wav_bytes), "rb") as w:
                        rate = w.getframerate()
                        ch = w.getnchannels()
                        sw = w.getsampwidth()
                        raw = w.readframes(w.getnframes())
                    pcm = convert_pcm_to_48k_stereo(raw, rate, ch, sw)
                    self._enqueue_pcm(pcm, buf)
                except (wave.Error, EOFError, ValueError):
                    pass
            else:
                self._enqueue_pcm(head, buf)
                while True:
                    part = self.conn.recv(8192)
                    if not part:
                        break
                    self._enqueue_pcm(part, buf)
            if buf:
                self.q.put(bytes(buf))
        except OSError:
            pass
        finally:
            try:
                self.conn.close()
            except OSError:
                pass
            self.q.put(None)

    def _recv_exact(self, n: int) -> bytes:
        out = bytearray()
        while len(out) < n:
            part = self.conn.recv(n - len(out))
            if not part:
                break
            out.extend(part)
        return bytes(out)

    def pop_chunk(self) -> bytes | None:
        if self.done:
            return None
        try:
            item = self.q.get_nowait()
        except queue.Empty:
            return b""  # still active, temporarily starved
        if item is None:
            self.done = True
            return None
        return item


class LynxMixer:
    def __init__(self, sock_path: Path = SOCK_PATH, hardware: bool = True):
        self.sock_path = Path(sock_path)
        self.hardware = hardware
        self._lock = threading.Lock()
        self._streams: list[_ClientStream] = []
        self._stop = threading.Event()
        self._aplay: subprocess.Popen | None = None
        self._speaker_open = False

    def _open_speaker(self) -> bool:
        if self._aplay is not None and self._aplay.poll() is None:
            return True
        if self.hardware:
            for ctrl, val in MIXER_ON:
                _amixer(ctrl, val)
            self._speaker_open = True
            try:
                self._aplay = subprocess.Popen(
                    [
                        "aplay", "-D", "hw:0,0",
                        "-t", "raw", "-f", "S16_LE", "-c", "2", "-r", "48000",
                        "--period-size=1024", "--buffer-size=4096", "-",
                    ],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                self._close_speaker()
                return False
        return True

    def _close_speaker(self) -> None:
        if self._aplay is not None:
            try:
                if self._aplay.stdin:
                    self._aplay.stdin.close()
                self._aplay.wait(timeout=1.0)
            except Exception:
                try:
                    self._aplay.kill()
                    self._aplay.wait(timeout=1.0)
                except Exception:
                    pass
            self._aplay = None
        if self._speaker_open and self.hardware:
            for ctrl, val in MIXER_OFF:
                _amixer(ctrl, val)
            self._speaker_open = False

    def _mix_loop(self) -> None:
        idle_since: float | None = None
        next_tick = time.monotonic()
        while not self._stop.is_set():
            with self._lock:
                alive: list[_ClientStream] = []
                chunks: list[bytes] = []
                for st in self._streams:
                    c = st.pop_chunk()
                    if c is None:
                        continue
                    alive.append(st)
                    if c:
                        chunks.append(c)
                self._streams = alive

            if chunks:
                idle_since = None
                mixed = mix_chunks(chunks)
                if self._open_speaker() and self._aplay and self._aplay.stdin:
                    try:
                        self._aplay.stdin.write(mixed)
                        self._aplay.stdin.flush()
                    except (BrokenPipeError, OSError):
                        self._close_speaker()
                next_tick = max(next_tick + FRAME_MS / 1000.0, time.monotonic())
                sleep_s = next_tick - time.monotonic()
                if sleep_s > 0:
                    time.sleep(sleep_s)
            elif alive:
                # Streams connected but briefly buffering; emit silence to avoid underrun
                if self._aplay and self._aplay.stdin:
                    try:
                        self._aplay.stdin.write(b"\x00" * BYTES_PER_CHUNK)
                        self._aplay.stdin.flush()
                    except (BrokenPipeError, OSError):
                        self._close_speaker()
                time.sleep(FRAME_MS / 1000.0)
                next_tick = time.monotonic()
            else:
                if self._aplay is not None:
                    if idle_since is None:
                        idle_since = time.monotonic()
                    elif time.monotonic() - idle_since >= IDLE_CLOSE_S:
                        self._close_speaker()
                        idle_since = None
                time.sleep(0.02)
                next_tick = time.monotonic()

        self._close_speaker()

    def serve(self) -> None:
        self.sock_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.sock_path.unlink()
        except FileNotFoundError:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(self.sock_path))
        os.chmod(self.sock_path, 0o666)
        srv.listen(16)
        srv.settimeout(0.5)

        mixer_t = threading.Thread(target=self._mix_loop, name="lynx-mixer-loop", daemon=True)
        mixer_t.start()
        try:
            while not self._stop.is_set():
                try:
                    conn, _ = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    break
                st = _ClientStream(conn)
                with self._lock:
                    self._streams.append(st)
        finally:
            self._stop.set()
            srv.close()
            try:
                self.sock_path.unlink()
            except FileNotFoundError:
                pass
            mixer_t.join(timeout=3.0)

    def stop(self) -> None:
        self._stop.set()


def send_wav(wav_path: str | Path, sock_path: Path = SOCK_PATH, timeout: float = 15.0) -> bool:
    """Helper for lynx-speech / lynx-media: stream a WAV file to lynx-mixer."""
    if not sock_path.exists():
        return False
    data = Path(wav_path).read_bytes()
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(str(sock_path))
        s.sendall(data)
        s.shutdown(socket.SHUT_WR)
        return True
    except OSError:
        return False
    finally:
        s.close()


def main() -> int:
    mixer = LynxMixer()

    def _sig(_s, _f):
        mixer.stop()

    signal.signal(signal.SIGTERM, _sig)
    signal.signal(signal.SIGINT, _sig)
    mixer.serve()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
