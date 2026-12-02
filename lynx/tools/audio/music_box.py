#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Play a custom melody on Lynx's music box! Pitch scale: C5=0, 0..11 is one octave, 12=C6, -12=C4 (semitones from C5), '.' is a pause. Unlimited pattern length. Mixes live with your voice via lynx-mixer!","parameters":{"type":"object","properties":{"period":{"type":"number","description":"Duration of each beat/step in seconds (e.g. 0.5 for half-second beats, 0.25 for faster)."},"instrument":{"type":"string","enum":["chime","bell","pluck","sine"],"description":"Instrument timbre to play ('chime' is a warm music-box chime)."},"pattern":{"type":"string","description":"Space-separated notes and pauses of unlimited length, e.g. '0 4 7 12 . 7 4 0' or '1 2 . 3'."}},"required":["period","instrument","pattern"],"additionalProperties":false},"timeout":15}
"""Drop-in Noobia tool & CLI: Lynx's music_box synthesizer!

Usage as CLI:
    music_box 0.5 chime 1 2 . 3
Usage as drop-in Noobia tool (JSON on stdin):
    {"period": 0.5, "instrument": "chime", "pattern": "0 4 7 12 . 7 4 0"}

Pitch convention (exact):
    0   = C5 (523.2511 Hz)
    1   = C#5 ... 11 = B5
    12  = C6 (1046.5023 Hz)
    -12 = C4 (261.6256 Hz)
    .   = pause for one period

Streams 48 kHz S16_LE stereo PCM chunk-by-chunk directly to `/run/lynx/audio_mixer.sock`
so patterns of unlimited length use constant O(1) memory and mix live with Lynx's voice!
"""

from __future__ import annotations

from array import array
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from typing import Iterable

SOCK_PATH = Path(os.environ.get("LYNX_MIXER_SOCK", "/run/lynx/audio_mixer.sock"))
SAMPLE_RATE = 48000
C5_HZ = 523.2511306011972
VOLUME = 0.14  # Gentle, pleasant level on Lynx's speaker (safe alongside speech)
VALID_INSTRUMENTS = ("chime", "bell", "pluck", "sine")


def semitone_to_hz(semitone: int) -> float:
    """Convert semitone offset from C5 (0=C5, 12=C6, -12=C4) to Hz."""
    clamped = max(-36, min(36, int(semitone)))
    return C5_HZ * (2.0 ** (clamped / 12.0))


def parse_pattern(pattern: str | list) -> list[int | None]:
    """Parse unlimited pattern into a list of semitone ints or None ('.' pause)."""
    if isinstance(pattern, list):
        tokens = [str(t).strip() for t in pattern]
    else:
        tokens = str(pattern or "").replace(",", " ").split()
    out: list[int | None] = []
    for tok in tokens:
        if not tok:
            continue
        if tok in (".", "-", "_", "rest", "pause"):
            out.append(None)
        else:
            try:
                out.append(int(tok))
            except ValueError:
                raise ValueError(f"Invalid note token {tok!r}: use integer semitones (C5=0) or '.' for pause")
    if not out:
        raise ValueError("Pattern must contain at least one note or '.' pause")
    return out


def render_step_pcm(semitone: int | None, period_s: float, instrument: str = "chime") -> bytes:
    """Render one beat/step as 48 kHz S16_LE stereo PCM."""
    n_frames = max(1, int(round(period_s * SAMPLE_RATE)))
    if semitone is None:
        return b"\x00" * (n_frames * 4)

    freq = semitone_to_hz(semitone)
    two_pi_f = 2.0 * math.pi * freq
    attack_frames = max(1, int(0.006 * SAMPLE_RATE))  # 6 ms click-free attack
    inst = instrument if instrument in VALID_INSTRUMENTS else "chime"

    # Decay rate tuned per instrument
    decay = {"chime": 5.5, "bell": 3.5, "pluck": 9.0, "sine": 2.5}[inst]
    scale = int(32767 * VOLUME)

    out = array("h", [0]) * (n_frames * 2)
    for i in range(n_frames):
        t = i / SAMPLE_RATE
        env = (i / attack_frames) if i < attack_frames else math.exp(-decay * t)
        # Gentle tail fade in last 5 ms to prevent click at step boundary
        rem = n_frames - 1 - i
        if rem < 240:
            env *= rem / 240.0

        ph = two_pi_f * t
        if inst == "chime":
            # Warm music-box chime: fundamental + octave + shimmering 3rd/metallic overtone
            val = (
                0.65 * math.sin(ph)
                + 0.24 * math.sin(2.0 * ph) * math.exp(-3.0 * t)
                + 0.11 * math.sin(2.756 * ph) * math.exp(-8.0 * t)
            )
        elif inst == "bell":
            val = (
                0.55 * math.sin(ph)
                + 0.25 * math.sin(2.0 * ph)
                + 0.15 * math.sin(3.0 * ph) * math.exp(-4.0 * t)
                + 0.05 * math.sin(4.2 * ph) * math.exp(-9.0 * t)
            )
        elif inst == "pluck":
            val = (
                0.60 * math.sin(ph)
                + 0.25 * math.sin(2.0 * ph) * math.exp(-6.0 * t)
                + 0.15 * math.sin(3.0 * ph) * math.exp(-12.0 * t)
            )
        else:
            val = math.sin(ph)

        sample = int(max(-32767, min(32767, val * env * scale)))
        out[i * 2] = sample
        out[i * 2 + 1] = sample
    return out.tobytes()


def stream_melody(steps: Iterable[int | None], period_s: float, instrument: str,
                  sock_path: Path = SOCK_PATH) -> None:
    """Stream unlimited melody chunk-by-chunk into lynx-mixer (O(1) memory)."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(30.0)
    s.connect(str(sock_path))
    try:
        for step in steps:
            pcm = render_step_pcm(step, period_s, instrument)
            s.sendall(pcm)
            # Pace streaming roughly with real time so unlimited melodies never overflow mixer queue
            time.sleep(max(0.0, period_s * 0.85))
        s.shutdown(socket.SHUT_WR)
    finally:
        s.close()


def _play_background(period_s: float, instrument: str, tokens: list[str]) -> None:
    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--play-now", str(period_s), instrument, *tokens],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )


def main() -> int:
    # Internal detached player mode
    if len(sys.argv) >= 4 and sys.argv[1] == "--play-now":
        period_s = max(0.05, min(4.0, float(sys.argv[2])))
        instrument = sys.argv[3].strip().lower()
        steps = parse_pattern(sys.argv[4:])
        stream_melody(steps, period_s, instrument)
        return 0

    # CLI mode: music_box 0.5 chime 1 2 . 3
    if len(sys.argv) >= 4:
        try:
            period_s = max(0.05, min(4.0, float(sys.argv[1])))
            instrument = sys.argv[2].strip().lower()
            steps = parse_pattern(sys.argv[3:])
            if not SOCK_PATH.exists():
                print(json.dumps({"ok": False, "error": f"lynx-mixer socket not found at {SOCK_PATH}"}))
                return 1
            stream_melody(steps, period_s, instrument)
            print(json.dumps({"ok": True, "instrument": instrument, "period": period_s, "steps": len(steps)}))
            return 0
        except (ValueError, OSError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}))
            return 1

    # Drop-in Noobia tool mode (JSON on stdin)
    try:
        args = json.loads(sys.stdin.read(65536) or "{}")
    except (OSError, ValueError):
        args = {}
    try:
        period_s = max(0.05, min(4.0, float(args.get("period", 0.5))))
        instrument = str(args.get("instrument") or "chime").strip().lower()
        if instrument not in VALID_INSTRUMENTS:
            raise ValueError(f"Unknown instrument {instrument!r}; choose from {list(VALID_INSTRUMENTS)}")
        raw_pat = args.get("pattern")
        steps = parse_pattern(raw_pat)
        if not SOCK_PATH.exists():
            print(json.dumps({"ok": False, "error": "lynx-mixer is not running yet."}))
            return 0
        tokens = ["." if st is None else str(st) for st in steps]
        total_s = round(period_s * len(steps), 2)
        # Always play in background so Lynx can immediately speak OVER her melody!
        _play_background(period_s, instrument, tokens)
        print(json.dumps({
            "ok": True,
            "playing": True,
            "instrument": instrument,
            "period_s": period_s,
            "steps": len(steps),
            "duration_s": total_s,
            "note": f"Playing {len(steps)}-step {instrument} melody ({total_s}s) via lynx-mixer.",
        }))
        return 0
    except (ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
