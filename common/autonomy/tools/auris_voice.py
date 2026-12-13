#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Auris: preferred tool for analysing voice properties (pitch, formants, loudness, speech rate, accent, vocal expression, sound events) or auditioning TTS voices on Nexus.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["analyse","compare","audition","health"]},"audio_path":{"type":"string","description":"Path to an audio file (for analyse)."},"audio_a_path":{"type":"string","description":"First audio file (for compare)."},"audio_b_path":{"type":"string","description":"Second audio file (for compare)."},"text":{"type":"string","description":"Sample text to synthesize across candidate voices (for audition)."},"voices":{"type":"array","items":{"type":"string"},"description":"Optional voice names or aliases (e.g. scottish, english, lessac)."},"profile":{"type":"string","enum":["quick","full"]}},"required":["action"],"additionalProperties":false},"timeout":120}
"""Drop-in autonomy tool: Auris voice perception via nexus_auris (:5054)."""
from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

AURIS_URL = os.environ.get("AURIS_SERVICE_URL", "http://192.168.100.106:5054")


def _post(path: str, payload: dict, timeout: int = 110) -> dict:
    req = urllib.request.Request(
        f"{AURIS_URL}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _maybe_inline_file(req: dict, path_key: str, b64_key: str, fmt_key: str) -> None:
    p_str = req.get(path_key)
    if p_str and Path(p_str).is_file() and not AURIS_URL.startswith("http://127.0.0.1"):
        p = Path(p_str)
        req[b64_key] = base64.b64encode(p.read_bytes()).decode("ascii")
        req[fmt_key] = p.suffix.lstrip(".") or "wav"
        req.pop(path_key, None)


def main() -> int:
    try:
        req = json.loads(sys.stdin.read(16384) or "{}")
        action = req.pop("action", "health")
        if action == "health":
            with urllib.request.urlopen(f"{AURIS_URL}/health", timeout=8) as r:
                out = json.loads(r.read().decode("utf-8"))
        elif action == "analyse":
            _maybe_inline_file(req, "audio_path", "audio_b64", "format")
            out = _post("/analyse", req)
        elif action == "compare":
            _maybe_inline_file(req, "audio_a_path", "audio_a_b64", "format_a")
            _maybe_inline_file(req, "audio_b_path", "audio_b_b64", "format_b")
            out = _post("/compare", req)
        elif action == "audition":
            out = _post("/audition", req)
        else:
            raise ValueError(f"Unknown action: {action}")
        print(json.dumps({"ok": True, "result": out}, ensure_ascii=False))
        return 0
    except (urllib.error.URLError, ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
