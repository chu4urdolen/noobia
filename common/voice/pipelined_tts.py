#!/usr/bin/env python3
"""Unified parallel & pipelined TTS client for every Noob (Rose's sentence pipeline pattern).

Splits text into natural sentences, synthesizes up to `parallel` sentences
concurrently against Nexus's shared `nexus_voice` (:5053) service, and plays
or yields each WAV in strict order as soon as it is ready — so sentence 1
starts speaking immediately while sentences 2..N synthesize in parallel.

Preserved Noob voice profiles (defined in nexus_voice :5053):
  - rose: en_GB-cori-high (pitch 0)
  - lynx: en_US-kristin-medium (pitch +500c, volume 0.20, 48kHz stereo)
  - iris: en_GB-alba-medium (Scottish, pitch +500c)
  - argus: en_US-norman-medium (pitch -100c, rate 0.88, SoX reverb 0.18)
  - banshee: en_US-ljspeech-medium (pitch +360c, rate 1.55)

CLI usage:
    noobia-say --noob iris "Iris reporting. All systems operational."
    noobia-say --noob rose --out /tmp/rose.wav "Welcome to Noobia."
    noobia-say --noob lynx --out /tmp/lynx.wav "Hello from Lynx!"
"""
from __future__ import annotations

import argparse
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
import fcntl
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

DEFAULT_VOICE_URL = os.environ.get("NOOBIA_VOICE_URL", "http://127.0.0.1:5053")


def clean_for_speech(text: str) -> str:
    """Strip markdown and symbols (*, `, #, >, /, \\, URLs) before TTS sentence splitting."""
    s = text.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"```[\s\S]*?```", " ", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"https?://\S+", " ", s)
    s = re.sub(r"(?m)^\s*(?:#{1,6}\s+|>\s*|[-*•]\s+)", "", s)
    s = re.sub(r"(?m)^\s*[-*_]{3,}\s*$", " ", s)
    s = re.sub(r"[*`~|^<>]+", "", s)
    s = re.sub(r"[/\\\-–—_]+", " ", s)
    return " ".join(s.split())


def split_sentences(text: str, max_chunk: int = 320) -> List[str]:
    """Split text into sentences for pipelined synthesis and playback."""
    cleaned = clean_for_speech(text)
    if not cleaned:
        return []
    raw_parts = re.split(r"(?<=[.!?;])\s+", cleaned)
    chunks: List[str] = []
    for part in raw_parts:
        part = part.strip()
        if not part:
            continue
        while len(part) > max_chunk:
            cut = part.rfind(" ", 0, max_chunk)
            if cut < 40:
                cut = max_chunk
            chunks.append(part[:cut].strip())
            part = part[cut:].strip()
        if part:
            chunks.append(part)
    return chunks or [cleaned]


def synthesize_sentence(
    sentence: str,
    *,
    noob: Optional[str] = None,
    voice: Optional[str] = None,
    pitch_cents: Optional[int] = None,
    rate: Optional[float] = None,
    volume: Optional[float] = None,
    sample_rate: Optional[int] = None,
    channels: Optional[int] = None,
    voice_url: str = DEFAULT_VOICE_URL,
    timeout: int = 60,
) -> bytes:
    payload: Dict[str, Any] = {"text": sentence}
    if noob:
        payload["noob"] = noob
    if voice:
        payload["voice"] = voice
    if pitch_cents is not None:
        payload["pitch_cents"] = int(pitch_cents)
    if rate is not None:
        payload["rate"] = float(rate)
    if volume is not None:
        payload["volume"] = float(volume)
    if sample_rate is not None:
        payload["sample_rate"] = int(sample_rate)
    if channels is not None:
        payload["channels"] = int(channels)

    req = urllib.request.Request(
        f"{voice_url}/say",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def stream_pipelined_wavs(
    text: str,
    *,
    parallel: int = 3,
    **kwargs: Any,
) -> Iterator[bytes]:
    """Yield WAV bytes for each sentence in order while synthesizing ahead in parallel."""
    sentences = split_sentences(text)
    if not sentences:
        return
    workers = max(1, min(int(parallel), len(sentences), 6))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures: List[Future[bytes]] = [
            pool.submit(synthesize_sentence, s, **kwargs) for s in sentences
        ]
        for fut in futures:
            yield fut.result()


def concat_wavs(wavs: List[bytes]) -> bytes:
    if len(wavs) == 1:
        return wavs[0]
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out_wf:
        for idx, blob in enumerate(wavs):
            with wave.open(io.BytesIO(blob), "rb") as in_wf:
                if idx == 0:
                    out_wf.setparams(in_wf.getparams())
                out_wf.writeframes(in_wf.readframes(in_wf.getnframes()))
    return buf.getvalue()


def _detect_player() -> Optional[List[str]]:
    for cmd in (["pw-play"], ["paplay"], ["aplay", "-q"], ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"]):
        if shutil.which(cmd[0]):
            return cmd
    return None


def play_wav_bytes(wav_bytes: bytes, player_cmd: Optional[List[str]] = None) -> None:
    cmd = player_cmd or _detect_player()
    if not cmd:
        raise RuntimeError("No audio player found (install pw-play, paplay, aplay, or ffplay, or use --out)")
    with tempfile.TemporaryDirectory(prefix="noobia-play-") as td:
        p = Path(td) / "utterance.wav"
        p.write_bytes(wav_bytes)
        env = os.environ.copy()
        runtime = Path(f"/run/user/{os.getuid()}")
        if cmd[0] == "pw-play" and "XDG_RUNTIME_DIR" not in env and runtime.is_dir():
            env["XDG_RUNTIME_DIR"] = str(runtime)
        subprocess.run(cmd + [str(p)], check=True, timeout=120, env=env)


def _playback_lock_path(lock_path: Optional[str | Path] = None) -> Path:
    """Return the per-machine speech serialization lock path."""
    if lock_path:
        return Path(lock_path)
    env_lock = os.environ.get("NOOBIA_SAY_LOCK", "").strip()
    if env_lock:
        return Path(env_lock)
    xdg = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if xdg and Path(xdg).is_dir():
        return Path(xdg) / "noobia-say.lock"
    runtime = Path(f"/run/user/{os.getuid()}")
    if runtime.is_dir():
        return runtime / "noobia-say.lock"
    return Path(tempfile.gettempdir()) / f"noobia-say-{os.getuid()}.lock"


@contextmanager
def _playback_lock(lock_path: Optional[str | Path] = None) -> Iterator[None]:
    """Hold an exclusive flock across an entire spoken utterance so callers never talk over each other."""
    path = _playback_lock_path(lock_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def speak_pipelined(
    text: str,
    *,
    parallel: int = 3,
    out_path: Optional[str | Path] = None,
    player: Optional[Callable[[bytes], None]] = None,
    lock_path: Optional[str | Path] = None,
    **kwargs: Any,
) -> int:
    """Synthesize sentences in parallel and play (or save) them in strict order."""
    if out_path:
        wavs = list(stream_pipelined_wavs(text, parallel=parallel, **kwargs))
        if not wavs:
            return 0
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(concat_wavs(wavs))
        return len(wavs)

    play_fn = player or play_wav_bytes
    count = 0
    with _playback_lock(lock_path):
        for wav_bytes in stream_pipelined_wavs(text, parallel=parallel, **kwargs):
            play_fn(wav_bytes)
            count += 1
    return count


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        prog="noobia-say",
        description="Unified parallel & pipelined TTS for all Noobs (via nexus_voice :5053)",
    )
    ap.add_argument("text", nargs="*", help="Text to speak (reads stdin if omitted)")
    ap.add_argument("--noob", choices=["rose", "lynx", "iris", "argus", "banshee"], help="Preserved Noob voice profile")
    ap.add_argument("--voice", help="Explicit Piper voice name")
    ap.add_argument("--pitch-cents", type=int, default=None)
    ap.add_argument("--rate", type=float, default=None)
    ap.add_argument("--volume", type=float, default=None)
    ap.add_argument("--parallel", type=int, default=3, help="Parallel sentence synthesis workers (default 3)")
    ap.add_argument("--url", default=DEFAULT_VOICE_URL, help="nexus_voice URL (default http://127.0.0.1:5053)")
    ap.add_argument("--out", help="Write concatenated WAV to file instead of playing")
    ap.add_argument("--profiles", action="store_true", help="List Noob voice profiles and exit")
    args = ap.parse_args(argv)

    if args.profiles:
        with urllib.request.urlopen(f"{args.url}/profiles", timeout=10) as r:
            print(r.read().decode("utf-8"))
        return 0

    text = " ".join(args.text).strip() if args.text else sys.stdin.read().strip()
    if not text:
        print("noobia-say: provide text as arguments or stdin", file=sys.stderr)
        return 2

    try:
        n = speak_pipelined(
            text,
            parallel=args.parallel,
            out_path=args.out,
            noob=args.noob,
            voice=args.voice,
            pitch_cents=args.pitch_cents,
            rate=args.rate,
            volume=args.volume,
            voice_url=args.url,
        )
        if args.out:
            print(f"Wrote {args.out} ({n} sentence(s), pipelined)")
        return 0
    except (urllib.error.URLError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"noobia-say error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
