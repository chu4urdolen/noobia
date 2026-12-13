#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Record a bounded audio clip (1-15 s) from your own microphone and optionally send it straight to Auris (:5054) for full voice/sound analysis. Actions: record (save a temporary WAV clip in /tmp/noobia-clips, auto-pruned to last 5), record_and_analyse (capture in memory and send directly to Auris without saving audio to disk), delete (remove a temporary clip).","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["record","record_and_analyse","delete"]},"seconds":{"type":"integer","minimum":1,"maximum":15,"description":"Clip length in seconds (1-15, default 5)."},"profile":{"type":"string","enum":["quick","full"],"description":"For record_and_analyse: Auris profile (default quick)."},"audio_path":{"type":"string","description":"For delete: path under /tmp/noobia-clips to remove."}},"required":["action"],"additionalProperties":false},"timeout":90}
"""Standalone drop-in autonomy tool: bounded microphone recording + Auris handoff.

Works on Lynx (/usr/local/bin/lynx_microphone_clip.py, 48 kHz S16LE mono PCM)
and generic Linux hosts with `arecord`. Stdlib-only so it runs directly from
/var/lib/noobia/tools/. No continuous recording; temporary clips are bounded.
"""
from __future__ import annotations

import base64
import io
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path

LYNX_CLIP_BIN = Path(os.environ.get("LYNX_MIC_CLIP_BIN", "/usr/local/bin/lynx_microphone_clip.py"))
AURIS_URL = os.environ.get("AURIS_SERVICE_URL", "http://192.168.100.106:5054")
CLIP_DIR = Path(os.environ.get("NOOBIA_CLIP_DIR", "/tmp/noobia-clips"))
MAX_KEPT_CLIPS = 5


def _pcm_to_wav(pcm: bytes, sample_rate: int = 48000, channels: int = 1) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buf.getvalue()


def _capture_wav(seconds: int) -> tuple[bytes, int]:
    if LYNX_CLIP_BIN.is_file():
        res = subprocess.run(
            ["/usr/bin/python3", str(LYNX_CLIP_BIN), str(seconds)],
            capture_output=True,
            timeout=seconds + 12,
            check=False,
        )
        if res.returncode != 0 or len(res.stdout) < 1600:
            err = (res.stderr or b"microphone capture failed").decode("utf-8", "replace").strip()
            raise RuntimeError(err[-200:] or "microphone capture returned empty PCM")
        return _pcm_to_wav(res.stdout, sample_rate=48000, channels=1), 48000

    arecord = shutil.which("arecord")
    if arecord:
        res = subprocess.run(
            [arecord, "-q", "-f", "S16_LE", "-r", "16000", "-c", "1", "-d", str(seconds), "-t", "wav", "-"],
            capture_output=True,
            timeout=seconds + 12,
            check=False,
        )
        if res.returncode != 0 or len(res.stdout) < 100:
            err = (res.stderr or b"arecord failed").decode("utf-8", "replace").strip()
            raise RuntimeError(err[-200:] or "arecord failed")
        return res.stdout, 16000

    raise RuntimeError("No supported microphone capture binary found (lynx_microphone_clip.py or arecord)")


def _prune_clips() -> None:
    if not CLIP_DIR.is_dir():
        return
    clips = sorted(CLIP_DIR.glob("clip_*.wav"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in clips[MAX_KEPT_CLIPS:]:
        old.unlink(missing_ok=True)


def main() -> int:
    try:
        req = json.loads(sys.stdin.read(8192) or "{}")
        action = req.get("action")
        seconds = int(req.get("seconds", 5))
        if not 1 <= seconds <= 15:
            raise ValueError("seconds must be between 1 and 15")

        if action == "delete":
            target = Path(str(req.get("audio_path") or "")).resolve()
            base = CLIP_DIR.resolve()
            if base not in target.parents or not target.name.startswith("clip_"):
                raise ValueError("Can only delete temporary clips inside /tmp/noobia-clips")
            existed = target.is_file()
            target.unlink(missing_ok=True)
            print(json.dumps({"ok": True, "deleted": existed, "audio_path": str(target)}))
            return 0

        wav_bytes, sr = _capture_wav(seconds)

        if action == "record":
            CLIP_DIR.mkdir(parents=True, exist_ok=True)
            clip_path = CLIP_DIR / f"clip_{int(time.time())}.wav"
            clip_path.write_bytes(wav_bytes)
            _prune_clips()
            print(json.dumps({
                "ok": True,
                "audio_path": str(clip_path),
                "duration_s": seconds,
                "sample_rate_hz": sr,
                "bytes": len(wav_bytes),
                "note": "Temporary clip; pass audio_path to auris_voice or delete when done.",
            }))
            return 0

        if action == "record_and_analyse":
            profile = str(req.get("profile") or "quick")
            payload = {
                "audio_b64": base64.b64encode(wav_bytes).decode("ascii"),
                "format": "wav",
                "profile": profile,
            }
            http_req = urllib.request.Request(
                f"{AURIS_URL}/analyse",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(http_req, timeout=80) as r:
                result = json.loads(r.read().decode("utf-8"))
            print(json.dumps({"ok": True, "duration_s": seconds, "sample_rate_hz": sr, "result": result}, ensure_ascii=False))
            return 0

        raise ValueError(f"Unknown action: {action}")
    except (urllib.error.URLError, ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
