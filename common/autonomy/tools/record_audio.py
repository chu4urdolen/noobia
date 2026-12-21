#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Record a short audio clip from your own microphone (1-15 s; on Lynx 1-10 s, her recorder's limit). Actions: record (a temporary WAV in /tmp/noobia-clips, only the last 5 stay; with keep=true it goes to your private kept clips instead), keep (move a temporary clip to your kept clips), list (all your clips), record_and_analyse (capture in memory and send directly to Auris :5054 on Nexus, nothing saved), delete (one clip, temporary or kept). Kept clips stay on this machine, only for you, until you delete them; nothing removes or sends them by itself. On Lynx every recording gives the people near you a heads-up first: a soft chime, a short pause, then words on your screen that the microphone is about to open, and a few seconds to answer or walk away; if the chime or the screen does not work, the microphone stays closed and you are told why.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["record","keep","list","record_and_analyse","delete"]},"seconds":{"type":"integer","minimum":1,"maximum":15,"description":"Clip length in seconds (default 5; on Lynx at most 10)."},"keep":{"type":"boolean","description":"For record: keep it until you delete it (default false)."},"profile":{"type":"string","enum":["quick","full"],"description":"For record_and_analyse: Auris profile (default quick)."},"audio_path":{"type":"string","description":"For keep and delete: the clip's path, as record or list gave it."}},"required":["action"],"additionalProperties":false},"timeout":90}
"""Standalone drop-in autonomy tool: bounded microphone recording + Auris handoff.

Works on Lynx (/usr/local/bin/lynx_microphone_clip.py, 48 kHz S16LE mono PCM)
and generic Linux hosts with `arecord`. Stdlib-only so it runs directly from
/var/lib/noobia/tools/. No continuous recording; temporary clips are bounded. Kept clips
(Lynx's wish, 2026-12-20) are private files that only their owner deletes.

Heads-up (her condition, 2026-12-21): "A soft chime first, then a short pause, and words on my screen saying the mic
is about to open", by day and night, also when one of her own programs records. No sign, no recording.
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
KEEP_DIR = Path(os.environ.get("NOOBIA_KEPT_CLIP_DIR", "/var/lib/noobia/clips"))
MAX_KEPT_CLIPS = 5                      # temporary ones; kept clips are never pruned
MIN_FREE_BYTES = 1_000_000_000          # a kept clip is refused, with this reason, when the disk is nearly full
MEDIA_BIN = os.environ.get("LYNX_MEDIA_BIN", "/usr/local/bin/lynx-media")
CHIME_S = 2.0                           # the chime (0.8 s), and the speaker is closed again: the microphone needs that
READ_S = float(os.environ.get("NOOBIA_HEADS_UP_READ_S", "4"))       # time to read the words, answer, or leave
SIGN_TITLE = "Microphone"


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


def _heads_up(seconds: int) -> None:
    """Chime, pause, words, time to read. Raises, with the microphone still closed, if a sign cannot be given."""
    try:
        run = subprocess.run([MEDIA_BIN, "play", "sound", "chime"], capture_output=True, text=True, timeout=8)
        failed = run.returncode and ((run.stderr or run.stdout).strip()[-120:] or f"exit {run.returncode}")
    except (OSError, subprocess.SubprocessError) as exc:
        failed = str(exc)
    if failed:
        raise RuntimeError(f"no heads-up, so the microphone stayed closed: the chime did not play ({failed})")
    time.sleep(min(CHIME_S, READ_S))
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import say_it_loud as screen
        scale, lines = screen.layout(f"My mic opens now for {seconds} s")
        screen.publish(screen.text_ppm(lines, scale), SIGN_TITLE, int(READ_S) + seconds + 5)
    except (ImportError, OSError, ValueError) as exc:
        raise RuntimeError(f"no heads-up, so the microphone stayed closed: no words on the screen ({exc})") from exc
    time.sleep(READ_S)


def _sign_off() -> None:
    """The microphone is closed: take our words off the screen, unless something else is shown there by now."""
    try:
        import say_it_loud as screen
        if (screen.display_dir() / "sketchbook_popup.meta").read_text().split("\n")[1] == SIGN_TITLE:
            screen.act({"action": "hide"})
    except (ImportError, OSError, ValueError, IndexError):
        pass                                # the words also end by themselves


def _prune_clips() -> None:
    if not CLIP_DIR.is_dir():
        return
    clips = sorted(CLIP_DIR.glob("clip_*.wav"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in clips[MAX_KEPT_CLIPS:]:
        old.unlink(missing_ok=True)


def _new_path(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for n in range(1, 100):
        path = folder / f"clip_{stamp}{'' if n == 1 else f'-{n}'}.wav"
        if not path.exists():
            return path
    raise RuntimeError("too many clips in one second")


def _own_clip(value) -> Path:
    path = Path(str(value or "")).resolve()
    if path.parent not in (CLIP_DIR.resolve(), KEEP_DIR.resolve()) or not path.name.startswith("clip_"):
        raise ValueError(f"not one of your clips; they are in {CLIP_DIR} and {KEEP_DIR} (action list)")
    return path


def _room_to_keep() -> None:
    KEEP_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    if shutil.disk_usage(KEEP_DIR).free < MIN_FREE_BYTES:
        raise RuntimeError("less than 1 GB free on this disk; delete something before keeping another clip")


def _list_clips() -> list[dict]:
    rows = []
    for folder, kept in ((KEEP_DIR, True), (CLIP_DIR, False)):
        for path in sorted(folder.glob("clip_*.wav")) if folder.is_dir() else []:
            with wave.open(str(path)) as wf:
                seconds = round(wf.getnframes() / wf.getframerate(), 1)
            rows.append({"audio_path": str(path), "kept": kept, "duration_s": seconds, "bytes": path.stat().st_size,
                         "recorded": time.strftime("%Y-%m-%d %H:%M", time.localtime(path.stat().st_mtime))})
    return rows


def main() -> int:
    try:
        req = json.loads(sys.stdin.read(8192) or "{}")
        action = req.get("action")
        seconds = int(req.get("seconds", 5))
        if not 1 <= seconds <= 15:
            raise ValueError("seconds must be between 1 and 15")

        if LYNX_CLIP_BIN.is_file() and seconds > 10:
            raise ValueError("this recorder takes 1 to 10 seconds")

        if action == "list":
            print(json.dumps({"ok": True, "clips": _list_clips()}))
            return 0

        if action == "keep":
            source = _own_clip(req.get("audio_path"))
            if source.parent != KEEP_DIR.resolve():
                _room_to_keep()
                target = _new_path(KEEP_DIR)
                shutil.copy2(source, target)       # /tmp is often another file system
                target.chmod(0o600)
                source.unlink()
                source = target
            print(json.dumps({"ok": True, "kept": True, "audio_path": str(source)}))
            return 0

        if action == "delete":
            target = _own_clip(req.get("audio_path"))
            existed = target.is_file()
            target.unlink(missing_ok=True)
            print(json.dumps({"ok": True, "deleted": existed, "audio_path": str(target)}))
            return 0

        if action not in ("record", "record_and_analyse"):     # before the microphone opens
            raise ValueError(f"Unknown action: {action}")
        keep = action == "record" and req.get("keep") is True
        if keep:
            _room_to_keep()

        warned = LYNX_CLIP_BIN.is_file()
        try:
            if warned:
                _heads_up(seconds)
            wav_bytes, sr = _capture_wav(seconds)
        finally:
            if warned:
                _sign_off()

        if action == "record":
            clip_path = _new_path(KEEP_DIR if keep else CLIP_DIR)
            with os.fdopen(os.open(clip_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as fh:
                fh.write(wav_bytes)
            if not keep:
                _prune_clips()
            print(json.dumps({
                "ok": True,
                "audio_path": str(clip_path),
                "kept": keep,
                "heads_up": "chime, then words on the screen" if warned else "none on this machine",
                "duration_s": seconds,
                "sample_rate_hz": sr,
                "bytes": len(wav_bytes),
                "note": ("Yours until you delete it." if keep else
                         "Temporary: only the last 5 stay, and none after a restart. Action keep saves it."),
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

    except (urllib.error.URLError, ValueError, RuntimeError, OSError, EOFError, wave.Error, subprocess.SubprocessError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
