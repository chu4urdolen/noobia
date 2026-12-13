#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Noobia Speak: unified parallel & pipelined text-to-speech via Nexus (:5053), preserving each Noob's own voice (rose, lynx, iris).","parameters":{"type":"object","properties":{"text":{"type":"string","maxLength":2400,"description":"Words to speak aloud."},"noob":{"type":"string","enum":["rose","lynx","iris"],"description":"Noob voice profile (defaults to NOOBIA_NOOB env var or iris)."},"rate":{"type":"number","minimum":0.5,"maximum":2.0},"out_path":{"type":"string","description":"Optional path to save WAV instead of playing."}},"required":["text"],"additionalProperties":false},"timeout":90}
"""Drop-in autonomy tool: unified parallel & pipelined TTS for every Noob."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get("NOOBIA", "/noobia"))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.voice.pipelined_tts import speak_pipelined  # noqa: E402


def main() -> int:
    try:
        req = json.loads(sys.stdin.read(16384) or "{}")
        text = str(req.get("text") or "").strip()
        if not text:
            raise ValueError("text is required")
        noob = req.get("noob") or os.environ.get("NOOBIA_NOOB") or "iris"
        voice_url = os.environ.get("NOOBIA_VOICE_URL", "http://192.168.100.106:5053")
        n = speak_pipelined(
            text,
            noob=noob,
            rate=req.get("rate"),
            out_path=req.get("out_path"),
            voice_url=voice_url,
        )
        print(json.dumps({"ok": True, "noob": noob, "sentences": n}, ensure_ascii=False))
        return 0
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
