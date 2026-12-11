#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Lynx's Spectrum Heartbeat: turns your live Wi-Fi and 5G RF spectrum (/run/lynx/spectrum.json) into a living lub-dub heartbeat and soft harmonic hum played through lynx-mixer. Tempo reflects AP density and channel utilization; pitch and shimmer reflect dominant channel and 5 GHz activity. Use action='pulse' (default) to hear the airwaves breathe, or action='describe' to read the current RF rhythm silently.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["pulse","describe"],"description":"'pulse' (default) plays the live RF heartbeat through lynx-mixer; 'describe' reports the computed BPM, key, and airwaves mood silently."},"beats":{"type":"integer","description":"Number of heartbeats to play (default 6, range 2..16)."},"mode":{"type":"string","enum":["warm","shimmer","quiet"],"description":"Sound character: 'warm' (default), 'shimmer' (brighter 5 GHz overtones), or 'quiet' (soft late-night pulse)."}},"required":[],"additionalProperties":false},"timeout":10}
"""Drop-in Noobia tool & CLI: Lynx's Spectrum Heartbeat (RF airwaves sonification).

Reads Lynx's live spectrum snapshot (/run/lynx/spectrum.json) and synthesizes a
gentle lub-dub heartbeat + harmonic air hum streamed directly to lynx-mixer
(/run/lynx/audio_mixer.sock) in 48 kHz S16_LE stereo PCM.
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
from typing import Any

SNAP_PATH = Path(os.environ.get("LYNX_SPECTRUM_SNAPSHOT", "/run/lynx/spectrum.json"))
SOCK_PATH = Path(os.environ.get("LYNX_MIXER_SOCK", "/run/lynx/audio_mixer.sock"))
SAMPLE_RATE = 48000
VALID_MODES = ("warm", "shimmer", "quiet")

# Pentatonic root notes (Hz, octave 4 — clearly audible on a phone micro-speaker)
_ROOT_NOTES: list[tuple[str, float]] = [
    ("C4", 261.63),
    ("D4", 293.66),
    ("E4", 329.63),
    ("G4", 392.00),
    ("A4", 440.00),
]


def load_spectrum(snap_path: Path = SNAP_PATH) -> dict[str, Any]:
    if not snap_path.is_file():
        raise FileNotFoundError(f"Spectrum snapshot not found at {snap_path}")
    data = json.loads(snap_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Spectrum snapshot is not a JSON object")
    return data


def _channel_number(dominant: Any) -> int:
    s = str(dominant or "")
    digits = "".join(ch for ch in s.split(":")[-1] if ch.isdigit())
    return int(digits) if digits else 1


def spectrum_to_rhythm(data: dict[str, Any], mode: str = "warm") -> dict[str, Any]:
    """Translate a spectrum.json snapshot into musical heartbeat parameters."""
    wifi = data.get("wifi") or {}
    cell = data.get("cellular_5g") or {}
    bands = wifi.get("bands") or {}

    ap_count = max(0, int(wifi.get("ap_count") or 0))
    fiveg_aps = max(0, int(bands.get("5GHz") or bands.get("5ghz") or 0))
    util_24 = max(0.0, float(wifi.get("max_24g_util_pct") or 0.0))
    util_5 = max(0.0, float(wifi.get("max_5g_util_pct") or 0.0))
    max_util = max(util_24, util_5)
    fiveg_crowded = bool(wifi.get("fiveg_crowded"))
    dominant = str(wifi.get("dominant_channel") or "2.4GHz:ch1")

    # Tempo: quiet room ~52-62 BPM, busy airspace up to ~104 BPM
    bpm = 50.0 + min(34.0, ap_count * 1.15) + min(24.0, max_util * 0.45)
    if fiveg_crowded:
        bpm += 4.0
    bpm = round(max(48.0, min(108.0, bpm)), 1)

    chan_num = _channel_number(dominant)
    note_name, hum_hz = _ROOT_NOTES[chan_num % len(_ROOT_NOTES)]
    # Warm heartbeat fundamental (audible on phone speakers via 1x/2x/3x harmonics)
    lub_hz = round(hum_hz * 0.75, 2)
    dub_hz = round(hum_hz * 1.0, 2)

    shimmer = min(1.0, (fiveg_aps / 8.0) + (0.25 if fiveg_crowded else 0.0))
    if mode == "shimmer":
        shimmer = min(1.0, shimmer + 0.35)
    elif mode == "quiet":
        shimmer *= 0.45

    if bpm < 64:
        mood = "calm and hushed"
    elif bpm < 80:
        mood = "steady and breathing"
    else:
        mood = "lively and bustling"

    return {
        "bpm": bpm,
        "beat_period_s": round(60.0 / bpm, 3),
        "key": note_name,
        "hum_hz": hum_hz,
        "lub_hz": lub_hz,
        "dub_hz": dub_hz,
        "shimmer": round(shimmer, 2),
        "mode": mode if mode in VALID_MODES else "warm",
        "mood": mood,
        "ap_count": ap_count,
        "fiveg_aps": fiveg_aps,
        "max_util_pct": round(max_util, 1),
        "dominant_channel": dominant,
        "cellular_5g_state": str(cell.get("operstate") or "unknown"),
    }


def render_beat_pcm(rhythm: dict[str, Any], beat_index: int = 0, total_beats: int = 6) -> bytes:
    """Render one heartbeat cycle (lub-dub + harmonic air hum) as 48 kHz S16_LE stereo PCM."""
    period_s = max(0.5, min(1.5, float(rhythm["beat_period_s"])))
    n_frames = max(1, int(round(period_s * SAMPLE_RATE)))
    lub_hz = float(rhythm["lub_hz"])
    dub_hz = float(rhythm["dub_hz"])
    hum_hz = float(rhythm["hum_hz"])
    shimmer = float(rhythm["shimmer"])
    mode = str(rhythm.get("mode") or "warm")

    base_vol = 0.18 if mode == "quiet" else 0.34
    scale = 32767.0 * base_vol
    dub_delay_s = min(0.24, period_s * 0.27)
    two_pi = 2.0 * math.pi

    # Gentle fade-in on beat 0 and fade-out on final beat
    fade_in_frames = int(0.18 * SAMPLE_RATE) if beat_index == 0 else 0
    fade_out_frames = int(0.22 * SAMPLE_RATE) if beat_index == total_beats - 1 else 0

    out = array("h", [0]) * (n_frames * 2)
    for i in range(n_frames):
        t = i / SAMPLE_RATE

        # Lub pulse (warm resonant thump with phone-speaker-audible 2nd & 3rd harmonics)
        lub_env = math.exp(-11.0 * t) * min(1.0, t / 0.008)
        lub = lub_env * (
            0.35 * math.sin(two_pi * lub_hz * t)
            + 0.42 * math.sin(two_pi * (lub_hz * 2.0) * t)
            + 0.20 * math.sin(two_pi * (lub_hz * 3.0) * t) * math.exp(-8.0 * t)
        )

        # Dub pulse (slightly higher, softer answer ~0.22s after lub)
        dt = t - dub_delay_s
        if dt > 0.0:
            dub_env = math.exp(-14.0 * dt) * min(1.0, dt / 0.008)
            dub = dub_env * (
                0.28 * math.sin(two_pi * dub_hz * dt)
                + 0.34 * math.sin(two_pi * (dub_hz * 2.0) * dt)
                + 0.14 * math.sin(two_pi * (dub_hz * 3.0) * dt) * math.exp(-10.0 * dt)
            )
        else:
            dub = 0.0

        # Continuous soft harmonic hum (root + fifth + gentle 5 GHz chime shimmer)
        breath = 0.72 + 0.28 * math.sin(two_pi * (t / period_s))
        hum_l = 0.22 * breath * (
            0.6 * math.sin(two_pi * hum_hz * t)
            + 0.4 * math.sin(two_pi * (hum_hz * 2.0) * t)
        )
        hum_r = 0.22 * breath * (
            0.6 * math.sin(two_pi * (hum_hz * 1.5) * t + 0.35)
            + 0.4 * math.sin(two_pi * (hum_hz * 3.0) * t + 0.35)
        )
        if shimmer > 0.01:
            shim_hz = hum_hz * 4.0
            shim = 0.14 * shimmer * breath * math.sin(two_pi * shim_hz * t)
            hum_l += shim
            hum_r += shim * 0.85

        env = 1.0
        if fade_in_frames and i < fade_in_frames:
            env *= i / fade_in_frames
        rem = n_frames - 1 - i
        if fade_out_frames and rem < fade_out_frames:
            env *= rem / fade_out_frames

        left = int(max(-32767, min(32767, (lub + dub + hum_l) * env * scale)))
        right = int(max(-32767, min(32767, (lub + dub + hum_r) * env * scale)))
        out[i * 2] = left
        out[i * 2 + 1] = right

    return out.tobytes()


def stream_heartbeat(rhythm: dict[str, Any], beats: int = 6, sock_path: Path = SOCK_PATH) -> None:
    """Stream heartbeat cycles chunk-by-chunk into lynx-mixer."""
    beats = max(2, min(16, int(beats)))
    period_s = float(rhythm["beat_period_s"])
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(30.0)
    s.connect(str(sock_path))
    try:
        for idx in range(beats):
            pcm = render_beat_pcm(rhythm, beat_index=idx, total_beats=beats)
            s.sendall(pcm)
            time.sleep(max(0.0, period_s * 0.85))
        s.shutdown(socket.SHUT_WR)
    finally:
        s.close()


def _play_background(rhythm: dict[str, Any], beats: int) -> None:
    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "--play-now", str(beats), json.dumps(rhythm)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )


def handle_request(args: dict[str, Any], *, snap_path: Path = SNAP_PATH,
                   sock_path: Path = SOCK_PATH, background: bool = True) -> dict[str, Any]:
    action = str(args.get("action") or "pulse").strip().lower()
    mode = str(args.get("mode") or "warm").strip().lower()
    if mode not in VALID_MODES:
        mode = "warm"
    beats = max(2, min(16, int(args.get("beats") or 6)))

    try:
        snap = load_spectrum(snap_path)
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": f"Spectrum snapshot unavailable: {exc}"}

    rhythm = spectrum_to_rhythm(snap, mode=mode)
    if action == "describe":
        return {"ok": True, "action": "describe", "played": False, **rhythm}

    if not sock_path.exists():
        return {"ok": False, "error": f"lynx-mixer socket not found at {sock_path}", **rhythm}

    if background:
        _play_background(rhythm, beats)
    else:
        stream_heartbeat(rhythm, beats=beats, sock_path=sock_path)
    return {
        "ok": True,
        "action": "pulse",
        "played": True,
        "beats": beats,
        "duration_s": round(beats * rhythm["beat_period_s"], 1),
        **rhythm,
    }


def main() -> int:
    if len(sys.argv) >= 4 and sys.argv[1] == "--play-now":
        beats = max(2, min(16, int(sys.argv[2])))
        rhythm = json.loads(sys.argv[3])
        stream_heartbeat(rhythm, beats=beats)
        return 0

    if len(sys.argv) >= 2 and sys.argv[1] in ("--describe", "describe"):
        print(json.dumps(handle_request({"action": "describe"})))
        return 0

    raw = sys.stdin.read().strip() if not sys.stdin.isatty() else ""
    try:
        args = json.loads(raw) if raw else {}
        if not isinstance(args, dict):
            raise ValueError("JSON input must be an object")
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": f"Invalid JSON input: {exc}"}))
        return 1

    res = handle_request(args)
    print(json.dumps(res))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
