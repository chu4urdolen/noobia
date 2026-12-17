"""MCP tool catalogue for Auris (loaded by common/mcp/noob_mcp.py).

Talks to the local nexus_auris HTTP service (:5054) over loopback.
Supports both local file paths (audio_path) and base64 uploads (audio_b64)
so Noobs on other machines (Iris, Lynx, Rose, Argus) do not need shared
filesystem access.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

AURIS_URL = os.environ.get("AURIS_SERVICE_URL", "http://127.0.0.1:5054")


def _http_json(method: str, path: str, payload: Optional[Dict[str, Any]] = None, timeout: int = 120) -> str:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(f"{AURIS_URL}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return json.dumps({"ok": False, "status": exc.code, "error": body})
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return json.dumps({
            "ok": False,
            "error": f"nexus_auris unreachable at {AURIS_URL}: {exc}. Start nexus_auris.service or run 'auris serve'.",
        })


def _audio_input_props() -> Dict[str, Any]:
    return {
        "audio_path": {"type": "string", "description": "Absolute path to an audio file on Nexus."},
        "audio_b64": {"type": "string", "description": "Base64-encoded audio bytes (for remote Noobs)."},
        "format": {"type": "string", "description": "Audio file extension when using audio_b64 (default: wav)."},
        "synthetic": {"type": "boolean", "description": "Mark input as synthetic/TTS speech."},
    }


def _make_analyse_handler(fixed_adapters: Optional[List[str]] = None) -> Callable[[Dict[str, Any]], str]:
    def handler(args: Dict[str, Any]) -> str:
        payload = dict(args or {})
        if fixed_adapters is not None:
            payload["adapters"] = fixed_adapters
        return _http_json("POST", "/analyse", payload, timeout=120)
    return handler


def load() -> List[Tuple[Dict[str, Any], Callable[[Dict[str, Any]], str]]]:
    return [
        (
            {
                "name": "auris_health",
                "description": "Auris: Check auditory perception service health, loaded models, and adapters.",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            },
            lambda _args: _http_json("GET", "/health", timeout=10),
        ),
        (
            {
                "name": "auris_audio_analyse",
                "description": "Auris: Run full or quick acoustic, speech, accent, expression, and sound-event analysis on an audio clip.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        **_audio_input_props(),
                        "profile": {"type": "string", "enum": ["quick", "full", "sound"], "description": "quick (CPU acoustic/VAD/STT), full (+neural accent/expression/embedding), or sound (general sound analysis: loudness envelope, onsets, pitch/hum, spectrum, AudioSet events)."},
                        "adapters": {"type": "array", "items": {"type": "string"}, "description": "Optional explicit adapter list."},
                    },
                    "additionalProperties": False,
                },
            },
            _make_analyse_handler(None),
        ),
        (
            {
                "name": "auris_voice_pitch",
                "description": "Auris: Measure pitch (F0 median, range, contour stats), F1-F4 formants, jitter, shimmer, and HNR.",
                "inputSchema": {"type": "object", "properties": _audio_input_props(), "additionalProperties": False},
            },
            _make_analyse_handler(["parselmouth_acoustics"]),
        ),
        (
            {
                "name": "auris_voice_accent",
                "description": "Auris: Estimate regional English accent scores (runs installed accent classifiers separately).",
                "inputSchema": {"type": "object", "properties": _audio_input_props(), "additionalProperties": False},
            },
            _make_analyse_handler(["accent_english5", "accent_ylacombe"]),
        ),
        (
            {
                "name": "auris_voice_expression",
                "description": "Auris: Estimate acoustic vocal expression (neutral, happy/upbeat, intense/angry, subdued/sad).",
                "inputSchema": {"type": "object", "properties": _audio_input_props(), "additionalProperties": False},
            },
            _make_analyse_handler(["expression_superb"]),
        ),
        (
            {
                "name": "auris_voice_activity",
                "description": "Auris: Detect speech segments, speech duration, and pause fraction via Silero VAD.",
                "inputSchema": {"type": "object", "properties": _audio_input_props(), "additionalProperties": False},
            },
            _make_analyse_handler(["silero_vad"]),
        ),
        (
            {
                "name": "auris_audio_events",
                "description": "Auris: Transcribe speech, detect language, and classify 527 AudioSet sound events via nexus_hear.",
                "inputSchema": {"type": "object", "properties": _audio_input_props(), "additionalProperties": False},
            },
            _make_analyse_handler(["nexus_hear"]),
        ),
        (
            {
                "name": "auris_audio_quality",
                "description": "Auris: Measure EBU R128 loudness (LUFS), true peak, RMS, clipping, and rough SNR.",
                "inputSchema": {"type": "object", "properties": _audio_input_props(), "additionalProperties": False},
            },
            _make_analyse_handler(["ffmpeg_loudness", "sox_quality"]),
        ),
        (
            {
                "name": "auris_voice_compare",
                "description": "Auris: Compare two voice recordings (acoustic deltas and WavLM cosine similarity; no human identification).",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "audio_a_path": {"type": "string"},
                        "audio_a_b64": {"type": "string"},
                        "format_a": {"type": "string"},
                        "audio_b_path": {"type": "string"},
                        "audio_b_b64": {"type": "string"},
                        "format_b": {"type": "string"},
                        "profile": {"type": "string", "enum": ["quick", "full", "sound"]},
                        "synthetic": {"type": "boolean"},
                    },
                    "additionalProperties": False,
                },
            },
            lambda args: _http_json("POST", "/compare", args or {}, timeout=180),
        ),
        (
            {
                "name": "auris_voice_audition",
                "description": "Auris: Synthesize identical text across candidate Piper TTS voices (e.g. scottish, english, lessac) and return comparable acoustic & classifier reports.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "Sample sentence to synthesize for every candidate voice."},
                        "voices": {"type": "array", "items": {"type": "string"}, "description": "Voice names or aliases (scottish, english, lessac, hfc, ljspeech, or all)."},
                        "pitch_cents": {"type": "integer", "minimum": -1200, "maximum": 1200},
                        "rate": {"type": "number", "minimum": 0.5, "maximum": 2.0},
                        "profile": {"type": "string", "enum": ["quick", "full", "sound"]},
                    },
                    "required": ["text"],
                    "additionalProperties": False,
                },
            },
            lambda args: _http_json("POST", "/audition", args or {}, timeout=240),
        ),
        (
            {
                "name": "auris_sound_analyse",
                "description": "Auris: General sound analysis (non-voice & environmental): what's sounding (527 AudioSet events), loudness over time, onsets/rhythm, dominant pitch or 50/60 Hz mains hum, and spectrum bands.",
                "inputSchema": {
                    "type": "object",
                    "properties": _audio_input_props(),
                    "additionalProperties": False,
                },
            },
            lambda args: _http_json("POST", "/sound/analyse", args or {}, timeout=120),
        ),
        (
            {
                "name": "auris_sound_compare",
                "description": "Auris: Compare two general sound recordings (MFCC timbre similarity, loudness/spectrum/onset deltas, shared vs unique sound events, and hum comparison).",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "audio_a_path": {"type": "string"},
                        "audio_a_b64": {"type": "string"},
                        "format_a": {"type": "string"},
                        "audio_b_path": {"type": "string"},
                        "audio_b_b64": {"type": "string"},
                        "format_b": {"type": "string"},
                    },
                    "additionalProperties": False,
                },
            },
            lambda args: _http_json("POST", "/sound/compare", args or {}, timeout=180),
        ),
    ]
