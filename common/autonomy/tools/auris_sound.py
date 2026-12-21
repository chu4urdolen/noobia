#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Auris general sound analysis on Nexus (:5054): analyse any recorded sound (what's sounding, loudness over time, onsets/rhythm, pitch or 50/60 Hz hum, spectrum bands) or compare two recordings. Accepts a local recording path, or on Iris an ESP32 SD card clip path returned by iris_listen (e.g. /audio/audio_12345.wav).","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["analyse","compare","health"]},"audio_path":{"type":"string","description":"Path to a local audio recording, or on Iris an ESP32 SD clip path like /audio/audio_12345.wav (for analyse)."},"audio_a_path":{"type":"string","description":"First recording path (local or Iris SD path, for compare)."},"audio_b_path":{"type":"string","description":"Second recording path (local or Iris SD path, for compare)."}},"required":["action"],"additionalProperties":false},"timeout":90}
"""Drop-in autonomy tool: Auris general sound analysis via nexus_auris (:5054)."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import socket
import sys
import time
import urllib.error
import urllib.request
from typing import Any

AURIS_URL = os.environ.get("AURIS_SERVICE_URL", "http://192.168.100.106:5054").rstrip("/")
BROKER_SOCKET = os.environ.get("IRIS_NRP_SOCKET", "/var/lib/noobia/iris/nrp.sock")
MAX_UPLOAD_BYTES = 16 * 1024 * 1024
SD_MAX_AUDIO_BYTES = 2 * 1024 * 1024
SD_CHUNK = 512
SD_READ_BUDGET_S = 35.0
SD_AUDIO_RE = re.compile(r"^/(?:audio|captured)/[A-Za-z0-9_.-]+\.(?:wav|pcm)$", re.I)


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


def _read_sd_audio(sd_path: str, sock_path: str = BROKER_SOCKET) -> bytes:
    """Fetch an audio clip from Iris's ESP32 SD card via NRP/1 SD_READ (never NEO_FILE_DOWNLOAD)."""
    if not SD_AUDIO_RE.fullmatch(sd_path):
        raise ValueError(f"Invalid ESP32 SD audio path: {sd_path!r}")
    data = bytearray()
    total_size: int | None = None
    deadline = time.monotonic() + SD_READ_BUDGET_S
    base = f"auris{os.getpid()}x{int(time.time() * 1000) % 100000}"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(15.0)
        s.connect(sock_path)
        with s.makefile("rb") as stream:
            n = 0
            while True:
                if time.monotonic() > deadline:
                    raise TimeoutError(f"SD audio read timed out after {len(data)} bytes for {sd_path}")
                req = f"{base}n{n}"
                n += 1
                s.sendall(f'NRP/1 {req} CALL_MIXED SD_READ {len(data)} {SD_CHUNK} "{sd_path}"\n'.encode("utf-8"))
                prefix = f"NRP/1 {req} "
                body = ""
                while True:
                    line = stream.readline(8192)
                    if not line:
                        raise RuntimeError("NRP broker closed while reading SD audio")
                    text = line.decode("utf-8", "replace").rstrip("\r\n")
                    if text.startswith(prefix):
                        body = text[len(prefix):]
                        break
                if not body.startswith("OK "):
                    raise ValueError(f"Could not read {sd_path} from ESP32 SD card: {body[:160]}")
                fields = dict(kv.split("=", 1) for kv in body.split() if "=" in kv)
                size = int(fields.get("size", "-1"))
                offset = int(fields.get("offset", "-1"))
                if total_size is None:
                    if not 1 <= size <= SD_MAX_AUDIO_BYTES:
                        raise ValueError(f"SD audio size {size} outside 1..{SD_MAX_AUDIO_BYTES} bytes")
                    total_size = size
                if size != total_size or offset != len(data):
                    raise ValueError(f"SD audio changed or chunk out of order for {sd_path}")
                chunk = bytes.fromhex(fields.get("data", ""))
                if not chunk and fields.get("eof") != "1":
                    raise ValueError(f"Empty SD_READ chunk before EOF for {sd_path}")
                data += chunk
                if fields.get("eof") == "1":
                    break
    if total_size is None or len(data) != total_size:
        raise ValueError(f"Short SD audio read for {sd_path}: {len(data)} of {total_size} bytes")
    return bytes(data)


def _inline_file(req: dict[str, Any], path_key: str, b64_key: str, fmt_key: str,
                 sd_reader=_read_sd_audio, broker_socket: str = BROKER_SOCKET) -> None:
    p_str = req.get(path_key)
    if not p_str:
        raise ValueError(f"Missing required argument '{path_key}'")
    p_str = str(p_str).strip()
    p = Path(p_str)
    if p.is_file():
        size = p.stat().st_size
        if size <= 0 or size > MAX_UPLOAD_BYTES:
            raise ValueError(f"Audio file size out of bounds ({size} bytes; max {MAX_UPLOAD_BYTES})")
        if not AURIS_URL.startswith(("http://127.0.0.1", "http://localhost")):
            req[b64_key] = base64.b64encode(p.read_bytes()).decode("ascii")
            req[fmt_key] = p.suffix.lstrip(".") or "wav"
            req.pop(path_key, None)
        return

    # On Iris (Neo), iris_listen saves clips on the ESP32's SD card (/audio/audio_*.wav).
    if SD_AUDIO_RE.fullmatch(p_str) and (sd_reader is not _read_sd_audio or Path(broker_socket).exists()):
        raw = sd_reader(p_str, broker_socket) if sd_reader is _read_sd_audio else sd_reader(p_str)
        if not raw or len(raw) > MAX_UPLOAD_BYTES:
            raise ValueError(f"SD audio size out of bounds ({len(raw)} bytes)")
        req[b64_key] = base64.b64encode(raw).decode("ascii")
        req[fmt_key] = Path(p_str).suffix.lstrip(".").lower() or "wav"
        req.pop(path_key, None)
        return

    raise ValueError(f"Audio file not found: {p}")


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
    except (urllib.error.URLError, ValueError, OSError, TimeoutError, RuntimeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
