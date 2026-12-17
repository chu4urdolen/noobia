#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Oculus: preferred tool for detecting objects, checking image quality, low-light night vision enhancement, open-vocabulary search, OCR, and scene comparison on Nexus.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["analyse","quality","find","compare","health"]},"image_path":{"type":"string","description":"Path to an image file."},"before_path":{"type":"string","description":"Earlier image path (for compare)."},"after_path":{"type":"string","description":"Later image path (for compare)."},"query":{"type":"string","description":"Object or phrase to find (for find)."},"profile":{"type":"string","enum":["auto","fast","night","deep","all"]},"ocr":{"type":"boolean"},"source":{"type":"string"}},"required":["action"],"additionalProperties":false},"timeout":120}
"""Drop-in autonomy tool: Oculus visual perception via nexus_oculus (:5056)."""
from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

OCULUS_URL = os.environ.get("OCULUS_SERVICE_URL", "http://192.168.100.106:5056")


def _post(path: str, payload: dict, timeout: int = 110) -> dict:
    req = urllib.request.Request(
        f"{OCULUS_URL}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _maybe_inline_file(req: dict, path_key: str, b64_key: str, fmt_key: str) -> None:
    p_str = req.get(path_key)
    if p_str and Path(p_str).is_file() and not OCULUS_URL.startswith("http://127.0.0.1"):
        p = Path(p_str)
        req[b64_key] = base64.b64encode(p.read_bytes()).decode("ascii")
        req[fmt_key] = p.suffix.lstrip(".") or "jpg"
        req.pop(path_key, None)


def main() -> int:
    try:
        req = json.loads(sys.stdin.read(16384) or "{}")
        action = req.pop("action", "health")
        if action == "health":
            with urllib.request.urlopen(f"{OCULUS_URL}/health", timeout=8) as r:
                out = json.loads(r.read().decode("utf-8"))
        elif action == "quality":
            _maybe_inline_file(req, "image_path", "image_b64", "format")
            out = _post("/quality", req, timeout=20)
        elif action == "analyse":
            _maybe_inline_file(req, "image_path", "image_b64", "format")
            out = _post("/analyse", req)
        elif action == "find":
            _maybe_inline_file(req, "image_path", "image_b64", "format")
            out = _post("/find", req)
        elif action == "compare":
            _maybe_inline_file(req, "before_path", "before_b64", "format_before")
            _maybe_inline_file(req, "after_path", "after_b64", "format_after")
            out = _post("/compare", req)
        else:
            raise ValueError(f"Unknown action: {action}")
        print(json.dumps({"ok": True, "result": out}, ensure_ascii=False))
        return 0
    except urllib.error.HTTPError as exc:          # the service says why; pass that on
        try:
            why = json.loads(exc.read(4096).decode("utf-8"))["error"]
        except (ValueError, KeyError, TypeError, OSError):
            why = str(exc)
        print(json.dumps({"ok": False, "error": why}, ensure_ascii=False))
        return 1
    except (urllib.error.URLError, ValueError, OSError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
