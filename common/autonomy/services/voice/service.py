#!/usr/bin/env python3
"""nexus_voice: a voice for any Noob, synthesized on Nexus's CPU (port 5053).

Tom, 2026-12-13: Iris gets a voice of her own. Piper turns text into speech,
SoX shifts the pitch, and the Noob's own machine plays the WAV it gets back.
Each Noob keeps their own voice: Rose is Cori, Lynx is Kristin (both have their
own services); new voices live in common/runtime/models/piper.

    POST /say   JSON {"text": "...", "voice": "en_GB-alba-medium",
                      "pitch_cents": 500, "rate": 1.0}
      -> audio/wav (mono, the voice's own sample rate)
         headers X-Voice, X-Pitch-Cents, X-Synth-Ms
    GET  /voices -> {"voices": ["en_GB-alba-medium", ...]}
    GET  /health -> {"status": "ok"|"degraded", "piper": bool, "sox": bool}

Limits: text 1..800 characters, pitch -1200..1200 cents, rate 0.5..2.0;
one synthesis at a time (CPU). Nothing is written outside a per-request
temporary directory, which is removed; text is never logged.
Run: python3 service.py [--port 5053] [--bind 0.0.0.0]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
VOICES = Path(os.environ.get("NEXUS_VOICE_MODELS", str(NOOBIA / "common/runtime/models/piper")))
PIPER = os.environ.get("NEXUS_PIPER_BIN", "/home/aria/piper/bin/piper-tts/piper")
SOX = shutil.which("sox") or "/usr/bin/sox"
DEFAULT_VOICE = "en_GB-alba-medium"
VOICE_RE = re.compile(r"^[A-Za-z]{2}_[A-Za-z]{2}-[a-z0-9_]+-(x_low|low|medium|high)$")
MAX_TEXT = 800
# Sentences of one reply are synthesized side by side (like Rose's voice pipeline); a few at
# a time keeps them inside the unit's CPUQuota (200%) without queueing a whole reply.
PARALLEL = max(1, min(int(os.environ.get("NEXUS_VOICE_PARALLEL", "3")), 8))
LOCK = threading.BoundedSemaphore(PARALLEL)


def voices() -> list[str]:
    return sorted(p.name[:-5] for p in VOICES.glob("*.onnx") if (VOICES / (p.name + ".json")).is_file()
                  and VOICE_RE.match(p.name[:-5]))


class BadRequest(ValueError):
    pass


def parse(body: bytes) -> dict:
    try:
        req = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BadRequest(f"body must be JSON: {exc}") from None
    if not isinstance(req, dict):
        raise BadRequest("body must be a JSON object")
    text = req.get("text")
    if not isinstance(text, str) or not text.strip():
        raise BadRequest("text is required")
    text = " ".join(text.split())  # one line: Piper reads one utterance per line
    if len(text) > MAX_TEXT:
        raise BadRequest(f"text is longer than {MAX_TEXT} characters")
    voice = req.get("voice", DEFAULT_VOICE)
    if not isinstance(voice, str) or not VOICE_RE.match(voice) or voice not in voices():
        raise BadRequest(f"unknown voice; GET /voices lists them")
    try:
        cents = int(req.get("pitch_cents", 0))
        rate = float(req.get("rate", 1.0))
    except (TypeError, ValueError):
        raise BadRequest("pitch_cents must be an integer and rate a number") from None
    if not -1200 <= cents <= 1200:
        raise BadRequest("pitch_cents must be within -1200..1200")
    if not 0.5 <= rate <= 2.0:
        raise BadRequest("rate must be within 0.5..2.0")
    return {"text": text, "voice": voice, "cents": cents, "rate": rate}


def synthesize(req: dict) -> bytes:
    with LOCK, tempfile.TemporaryDirectory(prefix="nexus-voice-") as tmp:
        raw, out = Path(tmp) / "raw.wav", Path(tmp) / "out.wav"
        # Piper's length_scale is the inverse of speed.
        subprocess.run([PIPER, "--model", str(VOICES / f"{req['voice']}.onnx"),
                        "--length_scale", f"{1.0 / req['rate']:.3f}", "--output_file", str(raw)],
                       input=req["text"].encode(), capture_output=True, timeout=60, check=True)
        if not raw.is_file() or raw.stat().st_size < 100:
            raise RuntimeError("piper produced no audio")
        if req["cents"]:
            # gain -1 first: pitch shifting can clip a few samples at full scale.
            subprocess.run([SOX, str(raw), str(out), "gain", "-1", "pitch", str(req["cents"])],
                           capture_output=True, timeout=60, check=True)
            return out.read_bytes()
        return raw.read_bytes()


class Handler(BaseHTTPRequestHandler):
    server_version = "nexus_voice/1"

    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        if self.path == "/health":
            ok = os.access(PIPER, os.X_OK) and os.access(SOX, os.X_OK) and bool(voices())
            self._json(200, {"status": "ok" if ok else "degraded", "piper": os.access(PIPER, os.X_OK),
                             "sox": os.access(SOX, os.X_OK), "voices": len(voices())})
        elif self.path == "/voices":
            self._json(200, {"voices": voices(), "default": DEFAULT_VOICE})
        else:
            self._json(404, {"error": "GET /health or /voices; POST /say"})

    def do_POST(self):  # noqa: N802
        if self.path != "/say":
            return self._json(404, {"error": "POST /say"})
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= 8192:
            return self._json(400, {"error": "JSON body of 1..8192 bytes required"})
        try:
            req = parse(self.rfile.read(length))
            start = time.monotonic()
            wav = synthesize(req)
        except BadRequest as exc:
            return self._json(400, {"error": str(exc)})
        except (subprocess.SubprocessError, OSError, RuntimeError) as exc:
            return self._json(500, {"error": f"synthesis failed: {type(exc).__name__}"})
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(wav)))
        self.send_header("X-Voice", req["voice"])
        self.send_header("X-Pitch-Cents", str(req["cents"]))
        self.send_header("X-Synth-Ms", str(int((time.monotonic() - start) * 1000)))
        self.end_headers()
        self.wfile.write(wav)

    def log_message(self, fmt, *args):  # never log text; only method, path and status
        if len(args) >= 2:
            self.server_log(f"{self.command} {self.path} {args[1]}")

    def server_log(self, line: str) -> None:
        print(f"[nexus_voice] {line}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=5053)
    ap.add_argument("--bind", default="127.0.0.1")
    args = ap.parse_args()
    ThreadingHTTPServer((args.bind, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
