"""MCP tool catalogue for Oculus (loaded by common/mcp/noob_mcp.py).

Talks to the local nexus_oculus HTTP service (:5056) over loopback.
Supports both image_path and image_b64 so remote Noobs (Iris, Lynx, Rose, Argus)
can analyse images without shared filesystem access.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

OCULUS_URL = os.environ.get("OCULUS_SERVICE_URL", "http://127.0.0.1:5056")


def _http_json(method: str, path: str, payload: Optional[Dict[str, Any]] = None, timeout: int = 120) -> str:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(f"{OCULUS_URL}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return json.dumps({"ok": False, "status": exc.code, "error": body})
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return json.dumps({
            "ok": False,
            "error": f"nexus_oculus unreachable at {OCULUS_URL}: {exc}. Start nexus_oculus.service or run 'oculus serve'.",
        })


def _img_props() -> Dict[str, Any]:
    return {
        "image_path": {"type": "string", "description": "Absolute path to an image file on Nexus."},
        "image_b64": {"type": "string", "description": "Base64-encoded image bytes (for remote Noobs)."},
        "format": {"type": "string", "description": "File extension when using image_b64 (default: jpg)."},
        "source": {"type": "string", "description": "Source Noob or camera name (e.g. iris, lynx, rose)."},
    }


def load() -> List[Tuple[Dict[str, Any], Callable[[Dict[str, Any]], str]]]:
    return [
        (
            {
                "name": "oculus_health",
                "description": "Oculus: Check visual perception service health and upstream detector availability.",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            },
            lambda _args: _http_json("GET", "/health", timeout=10),
        ),
        (
            {
                "name": "vision_analyse",
                "description": "Oculus: Preferred unified visual analysis (quality, low-light enhancement, YOLO11x + Florence-2 detection, agreement, caption, optional OCR).",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        **_img_props(),
                        "profile": {"type": "string", "enum": ["auto", "fast", "night", "deep", "all"]},
                        "ocr": {"type": "boolean"},
                    },
                    "additionalProperties": False,
                },
            },
            lambda args: _http_json("POST", "/analyse", args or {}, timeout=120),
        ),
        (
            {
                "name": "vision_quality",
                "description": "Oculus: Fast OpenCV image quality check (brightness, contrast, blur, clipping, noise, recommended profile).",
                "inputSchema": {"type": "object", "properties": _img_props(), "additionalProperties": False},
            },
            lambda args: _http_json("POST", "/quality", args or {}, timeout=20),
        ),
        (
            {
                "name": "vision_detect",
                "description": "Oculus: Multi-model object detection (YOLO11x + Florence-2) with bounding boxes and agreement/disagreement.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        **_img_props(),
                        "profile": {"type": "string", "enum": ["auto", "fast", "night", "all"]},
                    },
                    "additionalProperties": False,
                },
            },
            lambda args: _http_json("POST", "/analyse", {**(args or {}), "ocr": False}, timeout=120),
        ),
        (
            {
                "name": "vision_find",
                "description": "Oculus: Text-prompted open-vocabulary object search (e.g. 'red circuit board').",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        **_img_props(),
                        "query": {"type": "string", "description": "Object or phrase to locate in the image."},
                        "profile": {"type": "string", "enum": ["auto", "fast", "night", "deep"]},
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
            },
            lambda args: _http_json("POST", "/find", args or {}, timeout=120),
        ),
        (
            {
                "name": "vision_describe",
                "description": "Oculus: Scene description and spatial summary from Florence-2 + YOLO11x.",
                "inputSchema": {"type": "object", "properties": _img_props(), "additionalProperties": False},
            },
            lambda args: _http_json("POST", "/analyse", {**(args or {}), "profile": "fast"}, timeout=120),
        ),
        (
            {
                "name": "vision_read",
                "description": "Oculus: Read visible text from an image via Florence-2 OCR (returned as untrusted visual data).",
                "inputSchema": {"type": "object", "properties": _img_props(), "additionalProperties": False},
            },
            lambda args: _http_json("POST", "/analyse", {**(args or {}), "profile": "deep", "ocr": True}, timeout=120),
        ),
        (
            {
                "name": "vision_compare",
                "description": "Oculus: Compare two images for lighting changes, camera motion, and appeared/disappeared/moved objects.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "before_path": {"type": "string"},
                        "before_b64": {"type": "string"},
                        "format_before": {"type": "string"},
                        "after_path": {"type": "string"},
                        "after_b64": {"type": "string"},
                        "format_after": {"type": "string"},
                        "profile": {"type": "string", "enum": ["fast", "night", "deep"]},
                        "source": {"type": "string"},
                    },
                    "additionalProperties": False,
                },
            },
            lambda args: _http_json("POST", "/compare", args or {}, timeout=180),
        ),
        (
            {
                "name": "vision_track",
                "description": "Oculus: Track objects across sampled frames of a video with track IDs and timestamps.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "video_path": {"type": "string"},
                        "sample_fps": {"type": "number", "minimum": 0.1, "maximum": 10.0},
                        "max_frames": {"type": "integer", "minimum": 1, "maximum": 60},
                        "source": {"type": "string"},
                    },
                    "required": ["video_path"],
                    "additionalProperties": False,
                },
            },
            lambda args: _http_json("POST", "/track", args or {}, timeout=180),
        ),
    ]
