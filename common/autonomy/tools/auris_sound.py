#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Auris general sound analysis on Nexus (:5054): analyse any recorded sound (what's sounding, loudness over time, onsets/rhythm, pitch or 50/60 Hz hum, spectrum bands) or compare two recordings.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["analyse","compare","health"]},"audio_path":{"type":"string","description":"Path to a local audio recording (for analyse)."},"audio_a_path":{"type":"string","description":"First recording path (for compare)."},"audio_b_path":{"type":"string","description":"Second recording path (for compare)."}},"required":["action"],"additionalProperties":false},"timeout":90}
"""Drop-in autonomy tool: Auris general sound analysis via nexus_auris (:5054)."""
from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

AURIS_URL = os.environ.get("AURIS_SERVICE_URL", "http://192.168.100.106:5054").rstrip("/")
MAX_UPLOAD_BYTES = 16 * 1024 * 1024


def _http_json(method: str, path: str, payload: dict[str, Any] | None = None, timeout: int = 80) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(f"{AURIS_URL}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:400]
        raise ValueError(f"HTTP {exc.code}: {body or exc.reason}") from None


def _inline_file(req: dict[str, Any], path_key: str, b64_key: str, fmt_key: str) -> None:
    p_str = req.get(path_key)
    if not p_str:
        raise ValueError(f"Missing required argument '{path_key}'")
    p = Path(str(p_str))
    if not p.is_file():
        raise ValueError(f"Audio file not found: {p}")
    size = p.stat().st_size
    if size <= 0 or size > MAX_UPLOAD_BYTES:
        raise ValueError(f"Audio file size out of bounds ({size} bytes; max {MAX_UPLOAD_BYTES})")
    if not AURIS_URL.startswith(("http://127.0.0.1", "http://localhost")):
        req[b64_key] = base64.b64encode(p.read_bytes()).decode("ascii")
        req[fmt_key] = p.suffix.lstrip(".") or "wav"
        req.pop(path_key, None)


def _compact_analyse(res: dict[str, Any]) -> dict[str, Any]:
    snd = res.get("sound") or {}
    return {
        "duration_s": (res.get("audio_metadata") or {}).get("duration_s"),
        "summary": (res.get("description") or {}).get("text"),
        "sounds": ((res.get("events") or {}).get("all_sounds") or [])[:5],
        "transcript": (res.get("transcript") or {}).get("text"),
        "character": snd.get("character") or [],
        "loudness_envelope": snd.get("loudness_envelope"),
        "onsets": snd.get("onsets"),
        "tones_and_hum": snd.get("tones_and_hum"),
        "spectrum": {
            k: v for k, v in (snd.get("spectrum") or {}).items()
            if k != "mfcc_means"
        },
        "text_report": res.get("text_report"),
    }


def _compact_compare(res: dict[str, Any]) -> dict[str, Any]:
    return {
        "mfcc_cosine_similarity": res.get("mfcc_cosine_similarity"),
        "sound_deltas_b_minus_a": res.get("sound_deltas_b_minus_a"),
        "events_comparison": res.get("events_comparison"),
        "hum_comparison": res.get("hum_comparison"),
        "summary_a": ((res.get("sound_a") or {}).get("description") or {}).get("text"),
        "summary_b": ((res.get("sound_b") or {}).get("description") or {}).get("text"),
        "text_report": res.get("text_report"),
    }


def main() -> int:
    try:
        raw = sys.stdin.read(16384) if not sys.stdin.isatty() else ""
        req = json.loads(raw) if raw.strip() else {}
        if not isinstance(req, dict):
            raise ValueError("JSON object expected on stdin")
        action = str(req.pop("action", "health")).strip()
        if action == "health":
            out = _http_json("GET", "/health", timeout=8)
        elif action == "analyse":
            _inline_file(req, "audio_path", "audio_b64", "format")
            out = _compact_analyse(_http_json("POST", "/sound/analyse", req))
        elif action == "compare":
            _inline_file(req, "audio_a_path", "audio_a_b64", "format_a")
            _inline_file(req, "audio_b_path", "audio_b_b64", "format_b")
            out = _compact_compare(_http_json("POST", "/sound/compare", req))
        else:
            raise ValueError(f"Unknown action: {action!r} (expected analyse, compare, or health)")
        print(json.dumps({"ok": True, "result": out}, ensure_ascii=False))
        return 0
    except (urllib.error.URLError, ValueError, OSError, TimeoutError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
