#!/usr/bin/env python3
"""nexus_voice: unified parallel & pipelined Piper TTS service for all Noobs (port 5053).

Preserves every Noob's own voice while sharing one common engine:
  - Rose: en_GB-cori-high (pitch 0, rate 1.0)
  - Lynx: en_US-kristin-medium (pitch +500 cents, volume 0.20, 48kHz stereo for speaker safety)
  - Iris: en_GB-alba-medium (Scottish, pitch +500 cents, rate 1.0)
  - Argus: en_US-norman-medium (pitch -100 cents, rate 0.88, reverb_mix 0.18)
  - Banshee: en_US-ljspeech-medium (pitch +360 cents, rate 1.55)

Endpoints:
    POST /say       JSON {"text": "...", "noob": "rose"|"lynx"|"iris",
                          "voice": "...", "pitch_cents": 0, "rate": 1.0,
                          "volume": 1.0, "sample_rate": null, "channels": null}
                    -> audio/wav (multi-sentence text is synthesized in parallel!)
                    headers X-Voice, X-Noob, X-Pitch-Cents, X-Sentences, X-Synth-Ms
    GET  /voices    -> {"voices": [...], "default": "en_GB-alba-medium"}
    GET  /profiles  -> {"profiles": {"rose": {...}, "lynx": {...}, "iris": {...}}}
    GET  /health    -> {"status": "ok"|"degraded", "piper": bool, "sox": bool, "voices": n}

Limits: text 1..2400 characters (split into sentences synthesized in parallel),
pitch -1200..1200 cents, rate 0.5..2.0, volume 0.01..1.5.
Nothing is written outside a per-request temporary directory, which is removed;
text is never logged.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
VOICE_DIRS = [
    Path(os.environ.get("NEXUS_VOICE_MODELS", str(NOOBIA / "common/runtime/models/piper"))),
    Path(os.environ.get("NEXUS_PIPER_VOICES_EXTRA", "/home/aria/piper/voices")),
]
PIPER = os.environ.get("NEXUS_PIPER_BIN", "/home/aria/piper/bin/piper-tts/piper")
SOX = shutil.which("sox") or "/usr/bin/sox"
# One thread per sox. By default it splits a sentence over every core, and the threads then mostly wait for
# each other: 3.5 s instead of 0.06 s, 16 s for four at once. Lynx waits 8 s, then speaks with her spare voice.
SOX_CMD = [SOX, "--single-threaded"]
DEFAULT_VOICE = "en_GB-alba-medium"
VOICE_RE = re.compile(r"^[A-Za-z]{2}_[A-Za-z]{2}-[a-z0-9_]+-(x_low|low|medium|high)$")
MAX_TEXT = 2400
PARALLEL = max(1, min(int(os.environ.get("NEXUS_VOICE_PARALLEL", "4")), 8))
LOCK = threading.BoundedSemaphore(PARALLEL)

# Canonical preserved voice profiles for Noobia inhabitants
NOOB_PROFILES: Dict[str, Dict[str, Any]] = {
    "rose": {
        "voice": "en_GB-cori-high",
        "pitch_cents": 0,
        "rate": 1.0,
        "volume": 1.0,
        "sample_rate": None,
        "channels": None,
        "description": "Rose — British English (Cori high)",
    },
    "lynx": {
        "voice": "en_US-kristin-medium",
        "pitch_cents": 500,
        "rate": 1.0,
        "volume": 0.20,
        "sample_rate": 48000,
        "channels": 2,
        "description": "Lynx — US English (Kristin +500c, volume 0.20, 48kHz stereo speaker-safe)",
    },
    "iris": {
        "voice": "en_GB-alba-medium",
        "pitch_cents": 500,
        "rate": 1.0,
        "volume": 1.0,
        "sample_rate": None,
        "channels": None,
        "description": "Iris — Scottish English (Alba +500c)",
    },
    "argus": {
        "voice": "en_US-norman-medium",
        "pitch_cents": -100,
        "rate": 0.88,
        "volume": 1.0,
        "reverb_mix": 0.18,
        "sample_rate": None,
        "channels": None,
        "description": "Argus — Norman (-100c, rate 0.88, SoX reverb 0.18)",
    },
    "banshee": {
        "voice": "en_US-ljspeech-medium",
        "pitch_cents": 360,
        "rate": 1.55,
        "volume": 1.0,
        "reverb_mix": 0.0,
        "sample_rate": None,
        "channels": None,
        "description": "Banshee — LJSpeech (+360c, rate 1.55)",
    },
}


def _piper_compatible(meta_path: Path) -> bool:
    """Reject Piper models whose phoneme_id_map uses multi-codepoint keys unsupported by C++ piper."""
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        pmap = data.get("phoneme_id_map")
        if isinstance(pmap, dict) and any(len(k) != 1 for k in pmap):
            return False
    except (OSError, ValueError):
        return False
    return True


def discover_voice_map() -> Dict[str, Path]:
    """Discover all Piper-compatible .onnx models across common/runtime/models/piper and ~/piper/voices."""
    found: Dict[str, Path] = {}
    for root in VOICE_DIRS:
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*.onnx")):
            name = p.name[:-5]
            meta = p.with_name(p.name + ".json")
            if VOICE_RE.match(name) and meta.is_file() and _piper_compatible(meta):
                found.setdefault(name, p)
    return dict(sorted(found.items()))


def voices() -> List[str]:
    return list(discover_voice_map().keys())


def clean_for_speech(text: str) -> str:
    """Strip markdown and punctuation noise (*, `, #, >, /, \\, URLs) before TTS."""
    s = text.replace("\r\n", "\n").replace("\r", "\n")
    # Drop fenced code blocks
    s = re.sub(r"```[\s\S]*?```", " ", s)
    # Markdown links [label](url) -> label
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    # Strip raw URLs
    s = re.sub(r"https?://\S+", " ", s)
    # Strip leading markdown headings, blockquotes, and list markers per line
    s = re.sub(r"(?m)^\s*(?:#{1,6}\s+|>\s*|[-*•]\s+)", "", s)
    # Strip horizontal rules
    s = re.sub(r"(?m)^\s*[-*_]{3,}\s*$", " ", s)
    # Remove markdown emphasis / code / table symbols (keep \ / - for space replacement below)
    s = re.sub(r"[*`~|^<>]+", "", s)
    # Turn slashes, backslashes, dashes, and underscores into spaces
    s = re.sub(r"[/\\\-–—_]+", " ", s)
    return " ".join(s.split())


def split_sentences(text: str, max_chunk: int = 320) -> List[str]:
    """Split text into natural sentences for Rose-style parallel/pipelined synthesis."""
    cleaned = clean_for_speech(text)
    if not cleaned:
        return []
    # Split on sentence-ending punctuation followed by whitespace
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


class BadRequest(ValueError):
    pass


def parse(body: bytes) -> Dict[str, Any]:
    try:
        req = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BadRequest(f"body must be JSON: {exc}") from None
    if not isinstance(req, dict):
        raise BadRequest("body must be a JSON object")

    text = req.get("text")
    if not isinstance(text, str) or not text.strip():
        raise BadRequest("text is required")
    text = clean_for_speech(text)
    if not text:
        raise BadRequest("text has no speakable content after cleanup")
    if len(text) > MAX_TEXT:
        raise BadRequest(f"text is longer than {MAX_TEXT} characters")

    noob_name = req.get("noob")
    profile: Dict[str, Any] = {}
    if noob_name is not None:
        key = str(noob_name).strip().lower()
        if key not in NOOB_PROFILES:
            raise BadRequest(f"unknown noob profile '{noob_name}'; GET /profiles lists them")
        profile = NOOB_PROFILES[key]
        noob_name = key

    vmap = discover_voice_map()
    voice = req.get("voice") or profile.get("voice") or DEFAULT_VOICE
    if not isinstance(voice, str) or not VOICE_RE.match(voice) or voice not in vmap:
        raise BadRequest("unknown voice; GET /voices lists them")

    try:
        cents = int(req.get("pitch_cents", profile.get("pitch_cents", 0)))
        rate = float(req.get("rate", profile.get("rate", 1.0)))
        volume = float(req.get("volume", profile.get("volume", 1.0)))
        reverb_mix = float(req.get("reverb_mix", profile.get("reverb_mix", 0.0)))
        sample_rate = req.get("sample_rate", profile.get("sample_rate"))
        channels = req.get("channels", profile.get("channels"))
        if sample_rate is not None:
            sample_rate = int(sample_rate)
        if channels is not None:
            channels = int(channels)
    except (TypeError, ValueError):
        raise BadRequest("pitch_cents, sample_rate, channels must be ints; rate, volume must be numbers") from None

    if not -1200 <= cents <= 1200:
        raise BadRequest("pitch_cents must be within -1200..1200")
    if not 0.5 <= rate <= 2.0:
        raise BadRequest("rate must be within 0.5..2.0")
    if not 0.01 <= volume <= 1.5:
        raise BadRequest("volume must be within 0.01..1.5")
    if not 0.0 <= reverb_mix <= 0.5:
        raise BadRequest("reverb_mix must be within 0..0.5")
    if sample_rate is not None and not 8000 <= sample_rate <= 96000:
        raise BadRequest("sample_rate must be within 8000..96000")
    if channels is not None and channels not in (1, 2):
        raise BadRequest("channels must be 1 or 2")

    return {
        "text": text,
        "noob": noob_name,
        "voice": voice,
        "voice_path": str(vmap[voice]),
        "cents": cents,
        "rate": rate,
        "volume": volume,
        "reverb_mix": reverb_mix,
        "sample_rate": sample_rate,
        "channels": channels,
    }


def _synthesize_one(sentence: str, req: Dict[str, Any]) -> bytes:
    with LOCK, tempfile.TemporaryDirectory(prefix="nexus-voice-") as tmp:
        raw, out = Path(tmp) / "raw.wav", Path(tmp) / "out.wav"
        subprocess.run(
            [
                PIPER,
                "--model", req["voice_path"],
                "--length_scale", f"{1.0 / req['rate']:.3f}",
                "--output_file", str(raw),
            ],
            input=sentence.encode("utf-8"),
            capture_output=True,
            timeout=60,
            check=True,
        )
        if not raw.is_file() or raw.stat().st_size < 100:
            raise RuntimeError("piper produced no audio")

        need_sox = (
            req["cents"] != 0
            or abs(req["volume"] - 1.0) > 1e-4
            or req["sample_rate"] is not None
            or req["channels"] is not None
        )
        if not need_sox and not req["reverb_mix"]:
            return raw.read_bytes()

        # Run pitch & volume on native mono audio FIRST, then resample/upmix at the end
        # (avoids pitch-shifting 4x as many samples on 48 kHz stereo outputs like Lynx).
        cmd = [*SOX_CMD, str(raw), str(out)]
        effects: List[str] = []
        if req["cents"]:
            effects += ["gain", "-1", "pitch", str(req["cents"])]
        if abs(req["volume"] - 1.0) > 1e-4:
            effects += ["vol", f"{req['volume']:.4f}"]
        if req["sample_rate"] is not None:
            effects += ["rate", str(req["sample_rate"])]
        if req["channels"] is not None:
            effects += ["channels", str(req["channels"])]
        cmd += effects

        if need_sox:
            subprocess.run(cmd, capture_output=True, timeout=60, check=True)
        base = out if need_sox else raw
        if req["reverb_mix"]:
            wet, final = Path(tmp) / "wet.wav", Path(tmp) / "final.wav"
            subprocess.run([*SOX_CMD, str(base), str(wet), "pad", "0", "0.6", "reverb", "-w", "75", "55", "95", "60", "35", "3"], capture_output=True, timeout=60, check=True)
            subprocess.run([*SOX_CMD, "-m", "-v", "0.85", str(base), "-v", f"{req['reverb_mix']:.3f}", str(wet), str(final), "gain", "-n", "-2"], capture_output=True, timeout=60, check=True)
            return final.read_bytes()
        return base.read_bytes()


def _concat_wavs(wav_blobs: List[bytes]) -> bytes:
    if len(wav_blobs) == 1:
        return wav_blobs[0]
    buf = io.BytesIO()
    params = None
    with wave.open(buf, "wb") as out_wf:
        for idx, blob in enumerate(wav_blobs):
            with wave.open(io.BytesIO(blob), "rb") as in_wf:
                if idx == 0:
                    params = in_wf.getparams()
                    out_wf.setparams(params)
                out_wf.writeframes(in_wf.readframes(in_wf.getnframes()))
    return buf.getvalue()


def synthesize(req: Dict[str, Any]) -> tuple[bytes, int]:
    """Synthesize text, running multi-sentence utterances in parallel across CPU workers."""
    sentences = split_sentences(req["text"])
    if len(sentences) <= 1:
        return _synthesize_one(sentences[0], req), 1

    workers = min(PARALLEL, len(sentences))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        wavs = list(pool.map(lambda s: _synthesize_one(s, req), sentences))
    return _concat_wavs(wavs), len(sentences)


class Handler(BaseHTTPRequestHandler):
    server_version = "nexus_voice/2"

    def _json(self, code: int, obj: Dict[str, Any]) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        if self.path == "/health":
            vlist = voices()
            ok = os.access(PIPER, os.X_OK) and os.access(SOX, os.X_OK) and bool(vlist)
            self._json(200, {
                "status": "ok" if ok else "degraded",
                "piper": os.access(PIPER, os.X_OK),
                "sox": os.access(SOX, os.X_OK),
                "voices": len(vlist),
                "profiles": sorted(NOOB_PROFILES.keys()),
                "parallel_workers": PARALLEL,
            })
        elif self.path == "/voices":
            self._json(200, {"voices": voices(), "default": DEFAULT_VOICE})
        elif self.path == "/profiles":
            vmap = discover_voice_map()
            out = {
                k: {**v, "installed": v["voice"] in vmap}
                for k, v in NOOB_PROFILES.items()
            }
            self._json(200, {"profiles": out})
        else:
            self._json(404, {"error": "GET /health, /voices, or /profiles; POST /say"})

    def do_POST(self):  # noqa: N802
        if self.path != "/say":
            return self._json(404, {"error": "POST /say"})
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= 16384:
            return self._json(400, {"error": "JSON body of 1..16384 bytes required"})
        try:
            req = parse(self.rfile.read(length))
            start = time.monotonic()
            wav, n_sent = synthesize(req)
        except BadRequest as exc:
            return self._json(400, {"error": str(exc)})
        except (subprocess.SubprocessError, OSError, RuntimeError) as exc:
            return self._json(500, {"error": f"synthesis failed: {type(exc).__name__}"})
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(wav)))
        self.send_header("X-Voice", req["voice"])
        if req["noob"]:
            self.send_header("X-Noob", req["noob"])
        self.send_header("X-Pitch-Cents", str(req["cents"]))
        self.send_header("X-Sentences", str(n_sent))
        self.send_header("X-Synth-Ms", str(int((time.monotonic() - start) * 1000)))
        self.end_headers()
        self.wfile.write(wav)

    def log_message(self, fmt, *args):  # never log text; only method, path and status
        if len(args) >= 2:
            print(f"[nexus_voice] {self.command} {self.path} {args[1]}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=5053)
    ap.add_argument("--bind", default="127.0.0.1")
    args = ap.parse_args()
    ThreadingHTTPServer((args.bind, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
