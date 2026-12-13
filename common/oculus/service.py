#!/usr/bin/env python3
"""nexus_oculus: Oculus unified visual perception HTTP service on Nexus CPU (port 5056).

Endpoints:
    GET  /health    -> service status and upstream nexus_vision health
    POST /analyse   -> JSON {"image_path"|"image_b64", "profile", "source", "ocr", "find_query"}
                       OR raw image bytes with ?profile=auto&source=...&ocr=0&find=...
    POST /quality   -> OpenCV quality metrics only (fast, no neural model call)
    POST /find      -> JSON {"image_path"|"image_b64", "query", "profile", "source"}
    POST /compare   -> JSON {"before_path"|"before_b64", "after_path"|"after_b64", "profile", "source"}
    POST /track     -> JSON {"video_path", "sample_fps", "max_frames", "source"}

Privacy: uploaded images live only in a per-request temporary directory and are
deleted immediately after analysis.
"""
from __future__ import annotations

import argparse
import base64
import json
import shutil
import tempfile
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from . import SCHEMA_VERSION, __version__
from .orchestrator import (
    NEXUS_VISION_URL,
    analyse_image,
    compare_images,
    find_in_image,
    format_compare_report,
    format_text_report,
    track_video,
)
from .quality import ImageInputError, load_image_bgr, measure_quality

MAX_BODY_BYTES = 25 * 1024 * 1024
VISION_SEMAPHORE = threading.Semaphore(2)


def _resolve_image_arg(
    req: Dict[str, Any],
    path_key: str = "image_path",
    b64_key: str = "image_b64",
    fmt_key: str = "format",
) -> Tuple[Path, Optional[Path]]:
    if req.get(b64_key):
        try:
            raw = base64.b64decode(req[b64_key], validate=True)
        except Exception as exc:
            raise ImageInputError(f"Invalid base64 in {b64_key}: {exc}") from None
        ext = str(req.get(fmt_key) or "jpg").lstrip(".")[:6]
        td = Path(tempfile.mkdtemp(prefix="oculus-upload-"))
        p = td / f"upload.{ext}"
        p.write_bytes(raw)
        return p, td
    if req.get(path_key):
        p = Path(str(req[path_key]))
        if not p.is_file():
            raise ImageInputError(f"File not found: {p}")
        return p, None
    raise ImageInputError(f"Provide either '{path_key}' or '{b64_key}'")


def _check_nexus_vision() -> Dict[str, Any]:
    try:
        with urllib.request.urlopen(f"{NEXUS_VISION_URL}/health", timeout=3) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"status": "unreachable", "error": str(exc)}


class OculusHandler(BaseHTTPRequestHandler):
    server_version = f"nexus_oculus/{__version__}"

    def _send_json(self, code: int, obj: Any) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY_BYTES:
            raise ImageInputError(f"Request body must be 1..{MAX_BODY_BYTES} bytes")
        return self.rfile.read(length)

    def _read_json(self) -> Dict[str, Any]:
        raw = self._read_body()
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ImageInputError(f"Invalid JSON body: {exc}") from None
        if not isinstance(obj, dict):
            raise ImageInputError("JSON body must be an object")
        return obj

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            vis = _check_nexus_vision()
            self._send_json(200, {
                "status": "ok" if vis.get("status") == "ok" else "degraded",
                "version": __version__,
                "schema_version": SCHEMA_VERSION,
                "nexus_vision": vis,
            })
        else:
            self._send_json(404, {"error": "GET /health; POST /analyse, /quality, /find, /compare, /track"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        ctype = (self.headers.get("Content-Type") or "").lower()

        try:
            if path == "/quality":
                if "application/json" in ctype:
                    req = self._read_json()
                    img_path, td = _resolve_image_arg(req)
                else:
                    raw = self._read_body()
                    td = Path(tempfile.mkdtemp(prefix="oculus-q-"))
                    img_path = td / "upload.jpg"
                    img_path.write_bytes(raw)
                try:
                    img, _ = load_image_bgr(img_path)
                    self._send_json(200, {"quality": measure_quality(img)})
                finally:
                    if td and td.exists():
                        shutil.rmtree(td, ignore_errors=True)
                return

            if path == "/analyse":
                if "application/json" in ctype:
                    req = self._read_json()
                    img_path, td = _resolve_image_arg(req)
                    profile = str(req.get("profile") or "auto")
                    source = str(req.get("source") or "http")
                    include_ocr = bool(req.get("ocr", False))
                    find_query = req.get("find_query") or req.get("query")
                    capture_time = req.get("capture_time")
                else:
                    raw = self._read_body()
                    td = Path(tempfile.mkdtemp(prefix="oculus-an-"))
                    img_path = td / "upload.jpg"
                    img_path.write_bytes(raw)
                    profile = (qs.get("profile") or ["auto"])[0]
                    source = (qs.get("source") or ["http"])[0]
                    include_ocr = (qs.get("ocr") or ["0"])[0] in ("1", "true", "yes")
                    find_query = (qs.get("find") or [None])[0]
                    capture_time = None
                try:
                    with VISION_SEMAPHORE:
                        rep = analyse_image(
                            img_path,
                            profile=profile,
                            source=source,
                            capture_time=capture_time,
                            include_ocr=include_ocr,
                            find_query=find_query,
                        )
                    rep["text_report"] = format_text_report(rep)
                    self._send_json(200, rep)
                finally:
                    if td and td.exists():
                        shutil.rmtree(td, ignore_errors=True)
                return

            if path == "/find":
                req = self._read_json()
                img_path, td = _resolve_image_arg(req)
                try:
                    with VISION_SEMAPHORE:
                        rep = find_in_image(
                            img_path,
                            str(req.get("query") or ""),
                            profile=str(req.get("profile") or "auto"),
                            source=str(req.get("source") or "http"),
                        )
                    rep["text_report"] = format_text_report(rep)
                    self._send_json(200, rep)
                finally:
                    if td and td.exists():
                        shutil.rmtree(td, ignore_errors=True)
                return

            if path == "/compare":
                req = self._read_json()
                p_a, td_a = _resolve_image_arg(req, "before_path", "before_b64", "format_before")
                td_b: Optional[Path] = None
                try:
                    p_b, td_b = _resolve_image_arg(req, "after_path", "after_b64", "format_after")
                    with VISION_SEMAPHORE:
                        comp = compare_images(
                            p_a, p_b,
                            profile=str(req.get("profile") or "fast"),
                            source=str(req.get("source") or "http"),
                        )
                    comp["text_report"] = format_compare_report(comp)
                    self._send_json(200, comp)
                finally:
                    for td in (td_a, td_b):
                        if td and td.exists():
                            shutil.rmtree(td, ignore_errors=True)
                return

            if path == "/track":
                req = self._read_json()
                vpath = req.get("video_path")
                if not vpath:
                    raise ImageInputError("video_path is required")
                with VISION_SEMAPHORE:
                    tr = track_video(
                        str(vpath),
                        sample_fps=float(req.get("sample_fps", 1.0)),
                        max_frames=int(req.get("max_frames", 15)),
                        source=str(req.get("source") or "http"),
                    )
                self._send_json(200, tr)
                return

            self._send_json(404, {"error": "POST /analyse, /quality, /find, /compare, or /track"})
        except (ImageInputError, ValueError) as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": f"{type(exc).__name__}: {exc}"})

    def log_message(self, fmt: str, *args: Any) -> None:
        if len(args) >= 2:
            print(f"[nexus_oculus] {self.command} {self.path.split('?')[0]} {args[1]}", flush=True)


def serve(bind: str = "127.0.0.1", port: int = 5056) -> None:
    print(f"[nexus_oculus] listening on {bind}:{port}", flush=True)
    ThreadingHTTPServer((bind, port), OculusHandler).serve_forever()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=5056)
    ap.add_argument("--bind", default="127.0.0.1")
    args = ap.parse_args()
    serve(bind=args.bind, port=args.port)


if __name__ == "__main__":
    main()
