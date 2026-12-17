#!/usr/bin/env python3
"""nexus_auris: Auris auditory perception HTTP service on Nexus CPU (port 5054).

Endpoints:
    GET  /health          -> service status, adapter count, job queue stats
    GET  /adapters        -> adapter registry with versions, profiles, licenses
    POST /analyse         -> JSON {"audio_path"|"audio_b64", "profile", "adapters", "synthetic"}
                             OR raw audio bytes with query params ?profile=full&adapters=...&format=wav
    POST /compare         -> JSON {"audio_a_path"|"audio_a_b64", "audio_b_path"|"audio_b_b64", "profile"}
    POST /audition        -> JSON {"text", "voices", "pitch_cents", "rate", "profile"}
    POST /jobs            -> enqueue async analyse/compare/audition job -> {"job_id", "status"}
    GET  /jobs/<job_id>   -> poll async job status and result

Privacy: uploaded audio lives only in a per-request temporary directory and is
deleted immediately after analysis. Nothing is archived without explicit consent.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from . import SCHEMA_VERSION, __version__
from .adapters import _MODEL_CACHE, list_adapters
from .audio_io import AudioInputError, write_temp_audio_bytes
from .orchestrator import (
    analyse_audio,
    audition_voices,
    compare_voices,
    format_audition_report,
    format_compare_report,
    format_text_report,
)

MAX_BODY_BYTES = 25 * 1024 * 1024  # 25 MiB upload cap
MAX_JOBS_KEPT = 64
ANALYSIS_LOCK = threading.Semaphore(2)  # bound concurrent CPU analyses

_JOBS_LOCK = threading.Lock()
_JOBS: Dict[str, Dict[str, Any]] = {}
_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="auris-job")


def _resolve_audio_arg(
    req: Dict[str, Any],
    path_key: str = "audio_path",
    b64_key: str = "audio_b64",
    fmt_key: str = "format",
) -> Tuple[Path, Optional[Path]]:
    """Return (audio_path, temp_dir_to_cleanup)."""
    if req.get(b64_key):
        try:
            raw = base64.b64decode(req[b64_key], validate=True)
        except Exception as exc:
            raise AudioInputError(f"Invalid base64 in {b64_key}: {exc}") from None
        ext = str(req.get(fmt_key) or "wav").lstrip(".")
        tmp_dir, p = write_temp_audio_bytes(raw, suffix=f".{ext}")
        return p, tmp_dir
    if req.get(path_key):
        p = Path(str(req[path_key]))
        if not p.is_file():
            raise AudioInputError(f"File not found: {p}")
        return p, None
    raise AudioInputError(f"Provide either '{path_key}' or '{b64_key}'")


def _execute_analyse(req: Dict[str, Any]) -> Dict[str, Any]:
    audio_path, tmp_dir = _resolve_audio_arg(req)
    try:
        with ANALYSIS_LOCK:
            rep = analyse_audio(
                audio_path,
                profile=str(req.get("profile") or "full"),
                adapters=req.get("adapters"),
                captured_at=req.get("captured_at"),
                synthetic_hint=bool(req.get("synthetic", False)),
            )
        if req.get("include_text", True):
            rep["text_report"] = format_text_report(rep)
        return rep
    finally:
        if tmp_dir and tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)


def _execute_compare(req: Dict[str, Any]) -> Dict[str, Any]:
    path_a, tmp_a = _resolve_audio_arg(req, "audio_a_path", "audio_a_b64", "format_a")
    tmp_b: Optional[Path] = None
    try:
        path_b, tmp_b = _resolve_audio_arg(req, "audio_b_path", "audio_b_b64", "format_b")
        with ANALYSIS_LOCK:
            comp = compare_voices(
                path_a,
                path_b,
                profile=str(req.get("profile") or "full"),
                synthetic_hint=bool(req.get("synthetic", False)),
            )
        if req.get("include_text", True):
            comp["text_report"] = format_compare_report(comp)
        return comp
    finally:
        for td in (tmp_a, tmp_b):
            if td and td.exists():
                shutil.rmtree(td, ignore_errors=True)


def _execute_audition(req: Dict[str, Any]) -> Dict[str, Any]:
    with ANALYSIS_LOCK:
        aud = audition_voices(
            text=str(req.get("text") or ""),
            voices=req.get("voices"),
            pitch_cents=int(req.get("pitch_cents", 0)),
            rate=float(req.get("rate", 1.0)),
            profile=str(req.get("profile") or "full"),
        )
    if req.get("include_text", True):
        aud["text_report"] = format_audition_report(aud)
    return aud


def _submit_job(action: str, req: Dict[str, Any]) -> Dict[str, Any]:
    job_id = uuid.uuid4().hex[:12]
    record = {
        "job_id": job_id,
        "action": action,
        "status": "queued",
        "created_at": time.time(),
        "started_at": None,
        "finished_at": None,
        "result": None,
        "error": None,
    }
    with _JOBS_LOCK:
        if len(_JOBS) >= MAX_JOBS_KEPT:
            oldest = sorted(_JOBS.items(), key=lambda kv: kv[1]["created_at"])[: len(_JOBS) - MAX_JOBS_KEPT + 1]
            for k, _ in oldest:
                _JOBS.pop(k, None)
        _JOBS[job_id] = record

    def _worker() -> None:
        with _JOBS_LOCK:
            _JOBS[job_id]["status"] = "running"
            _JOBS[job_id]["started_at"] = time.time()
        try:
            if action == "analyse":
                res = _execute_analyse(req)
            elif action == "compare":
                res = _execute_compare(req)
            elif action == "audition":
                res = _execute_audition(req)
            else:
                raise ValueError(f"Unsupported job action: {action}")
            with _JOBS_LOCK:
                _JOBS[job_id]["status"] = "done"
                _JOBS[job_id]["result"] = res
                _JOBS[job_id]["finished_at"] = time.time()
        except Exception as exc:  # noqa: BLE001
            with _JOBS_LOCK:
                _JOBS[job_id]["status"] = "error"
                _JOBS[job_id]["error"] = f"{type(exc).__name__}: {exc}"
                _JOBS[job_id]["finished_at"] = time.time()

    _EXECUTOR.submit(_worker)
    return {"job_id": job_id, "status": "queued", "action": action}


class AurisHandler(BaseHTTPRequestHandler):
    server_version = f"nexus_auris/{__version__}"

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
            raise AudioInputError(f"Request body must be 1..{MAX_BODY_BYTES} bytes")
        return self.rfile.read(length)

    def _read_json(self) -> Dict[str, Any]:
        raw = self._read_body()
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AudioInputError(f"Invalid JSON body: {exc}") from None
        if not isinstance(obj, dict):
            raise AudioInputError("JSON body must be an object")
        return obj

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/health":
            with _JOBS_LOCK:
                active = sum(1 for j in _JOBS.values() if j["status"] in ("queued", "running"))
                total = len(_JOBS)
            self._send_json(200, {
                "status": "ok",
                "version": __version__,
                "schema_version": SCHEMA_VERSION,
                "adapters": len(list_adapters()),
                "loaded_models": sorted(_MODEL_CACHE.keys()),
                "jobs": {"active": active, "retained": total},
            })
        elif path == "/adapters":
            self._send_json(200, {"adapters": list_adapters()})
        elif path.startswith("/jobs/"):
            job_id = path.split("/", 2)[2].strip()
            with _JOBS_LOCK:
                job = _JOBS.get(job_id)
            if not job:
                self._send_json(404, {"error": f"Unknown job_id: {job_id}"})
            else:
                self._send_json(200, job)
        else:
            self._send_json(404, {"error": "GET /health, /adapters, /jobs/<id>; POST /analyse, /compare, /audition, /jobs"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        ctype = (self.headers.get("Content-Type") or "").lower()

        try:
            if path == "/analyse":
                if "application/json" in ctype:
                    req = self._read_json()
                    res = _execute_analyse(req)
                else:
                    raw = self._read_body()
                    ext = (qs.get("format") or ["wav"])[0]
                    tmp_dir, audio_path = write_temp_audio_bytes(raw, suffix=f".{ext.lstrip('.')}")
                    try:
                        adapters_param = (qs.get("adapters") or [None])[0]
                        adapters = [a.strip() for a in adapters_param.split(",") if a.strip()] if adapters_param else None
                        with ANALYSIS_LOCK:
                            res = analyse_audio(
                                audio_path,
                                profile=(qs.get("profile") or ["full"])[0],
                                adapters=adapters,
                                synthetic_hint=(qs.get("synthetic") or ["0"])[0] in ("1", "true", "yes"),
                            )
                        res["text_report"] = format_text_report(res)
                    finally:
                        shutil.rmtree(tmp_dir, ignore_errors=True)
                self._send_json(200, res)
            elif path == "/sound/analyse":
                if "application/json" in ctype:
                    req = self._read_json()
                    req.setdefault("profile", "sound")
                    res = _execute_analyse(req)
                else:
                    raw = self._read_body()
                    ext = (qs.get("format") or ["wav"])[0]
                    tmp_dir, audio_path = write_temp_audio_bytes(raw, suffix=f".{ext.lstrip('.')}")
                    try:
                        with ANALYSIS_LOCK:
                            res = analyse_audio(audio_path, profile="sound")
                        res["text_report"] = format_text_report(res)
                    finally:
                        shutil.rmtree(tmp_dir, ignore_errors=True)
                self._send_json(200, res)
            elif path == "/sound/compare":
                req = self._read_json()
                req["profile"] = "sound"
                res = _execute_compare(req)
                self._send_json(200, res)
            elif path == "/compare":
                res = _execute_compare(self._read_json())
                self._send_json(200, res)
            elif path == "/audition":
                res = _execute_audition(self._read_json())
                self._send_json(200, res)
            elif path == "/jobs":
                req = self._read_json()
                action = str(req.get("action") or "analyse")
                res = _submit_job(action, req)
                self._send_json(202, res)
            else:
                self._send_json(404, {"error": "POST /analyse, /compare, /audition, or /jobs"})
        except (AudioInputError, ValueError) as exc:
            self._send_json(400, {"error": str(exc)})
        except RuntimeError as exc:
            self._send_json(503, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._send_json(500, {"error": f"{type(exc).__name__}: {exc}"})

    def log_message(self, fmt: str, *args: Any) -> None:
        if len(args) >= 2:
            print(f"[nexus_auris] {self.command} {self.path.split('?')[0]} {args[1]}", flush=True)


def serve(bind: str = "127.0.0.1", port: int = 5054) -> None:
    print(f"[nexus_auris] listening on {bind}:{port}", flush=True)
    ThreadingHTTPServer((bind, port), AurisHandler).serve_forever()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=5054)
    ap.add_argument("--bind", default="127.0.0.1")
    args = ap.parse_args()
    serve(bind=args.bind, port=args.port)


if __name__ == "__main__":
    main()
