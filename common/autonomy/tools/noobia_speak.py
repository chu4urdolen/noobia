#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Noobia Speak: unified parallel & pipelined text-to-speech via Nexus (:5053), preserving each Noob's own voice (rose, lynx, iris, argus, banshee).","parameters":{"type":"object","properties":{"text":{"type":"string","description":"Words to speak aloud (split into sentences automatically; any length)."},"noob":{"type":"string","enum":["rose","lynx","iris","argus","banshee"],"description":"Noob voice profile (defaults to NOOBIA_NOOB env var or iris)."},"rate":{"type":"number","minimum":0.5,"maximum":2.0},"out_path":{"type":"string","description":"Optional path to save WAV instead of playing."}},"required":["text"],"additionalProperties":false},"timeout":90}
"""Standalone drop-in autonomy tool: unified parallel & pipelined TTS via nexus_voice (:5053).

Uses only Python stdlib so it works directly from /var/lib/noobia/tools/ on any Noob host.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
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
from typing import Any, Dict, List, Optional


def _split_sentences(text: str, max_chunk: int = 320) -> List[str]:
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    parts = [p.strip() for p in re.split(r"(?<=[.!?;])\s+", cleaned) if p.strip()]
    out: List[str] = []
    for part in parts:
        while len(part) > max_chunk:
            cut = part.rfind(" ", 0, max_chunk)
            cut = cut if cut >= 40 else max_chunk
            out.append(part[:cut].strip())
            part = part[cut:].strip()
        if part:
            out.append(part)
    return out or [cleaned]


def _synth_one(sentence: str, noob: str, rate: Optional[float], voice_url: str) -> bytes:
    payload: Dict[str, Any] = {"text": sentence, "noob": noob}
    if rate is not None:
        payload["rate"] = float(rate)
    req = urllib.request.Request(
        f"{voice_url}/say",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def _concat_wavs(wavs: List[bytes]) -> bytes:
    if len(wavs) == 1:
        return wavs[0]
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out_wf:
        for i, blob in enumerate(wavs):
            with wave.open(io.BytesIO(blob), "rb") as in_wf:
                if i == 0:
                    out_wf.setparams(in_wf.getparams())
                out_wf.writeframes(in_wf.readframes(in_wf.getnframes()))
    return buf.getvalue()


def _play(wav_bytes: bytes) -> None:
    cmd = None
    for cand in (["paplay"], ["aplay", "-q"], ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"]):
        if shutil.which(cand[0]):
            cmd = cand
            break
    if not cmd:
        raise RuntimeError("No audio player found (paplay, aplay, or ffplay)")
    with tempfile.TemporaryDirectory(prefix="noobia-play-") as td:
        p = Path(td) / "utterance.wav"
        p.write_bytes(wav_bytes)
        subprocess.run(cmd + [str(p)], check=True, timeout=90)


def main() -> int:
    try:
        req = json.loads(sys.stdin.read(16384) or "{}")
        text = str(req.get("text") or "").strip()
        if not text:
            raise ValueError("text is required")
        noob = str(req.get("noob") or os.environ.get("NOOBIA_NOOB") or "iris")
        rate = req.get("rate")
        out_path = req.get("out_path")
        voice_url = os.environ.get("NOOBIA_VOICE_URL", "http://192.168.100.106:5053")

        sentences = _split_sentences(text)
        workers = max(1, min(3, len(sentences)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_synth_one, s, noob, rate, voice_url) for s in sentences]
            if out_path:
                wavs = [f.result() for f in futs]
                p = Path(out_path)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(_concat_wavs(wavs))
            else:
                for f in futs:
                    _play(f.result())

        print(json.dumps({"ok": True, "noob": noob, "sentences": len(sentences)}, ensure_ascii=False))
        return 0
    except (urllib.error.URLError, ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
