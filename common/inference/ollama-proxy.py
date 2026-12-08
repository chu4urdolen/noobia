#!/usr/bin/env python3
"""Authenticated LAN inference endpoint backed by Nexus's loopback Ollama."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
from pathlib import Path
import threading
import time
from urllib.parse import urlsplit

import usage_ledger


MODEL_ALIAS = "qwen3.8-27b"
OLLAMA_MODEL = "qwen3.8:27b"
LEGACY_MODEL_ALIASES = {"gpt-oss-20b"}
# Embeddings for Noobs' private memory search (Gwyn, 2026-12-03). Already loaded beside Qwen
# (OLLAMA_MAX_LOADED_MODELS=2), so serving it never evicts Qwen. Only on /v1/embeddings.
EMBED_MODEL = "qwen3-embedding:0.6b"
KEY_FILE = Path("/home/aria/.config/noobia/gpt-oss-20b.api-key")
ALLOWED_POST = {"/v1/chat/completions", "/v1/responses", "/v1/embeddings"}
GPU_INFERENCE_PATHS = {"/v1/chat/completions", "/v1/responses", "/api/chat", "/api/generate"}
MAX_BODY = 16 * 1024 * 1024
LOW_PRIORITY_IDLE_WAIT_S = 2.0


class GpuArbiter:
    """Priority GPU queue in front of Ollama.

    - High-priority requests (Lynx / LAN Noobs) acquire immediately when the GPU is free.
    - Low-priority requests (Dushich Helper & Solo) wait until the GPU is free with no
      high-priority waiters AND has been idle for `low_idle_wait_s` (2.0 s).
    """

    def __init__(self, low_idle_wait_s: float = LOW_PRIORITY_IDLE_WAIT_S,
                 clock=time.monotonic) -> None:
        self.low_idle_wait_s = float(low_idle_wait_s)
        self._clock = clock
        self._cond = threading.Condition()
        self._busy = False
        self._holder: str | None = None
        self._high_waiting = 0
        self._low_waiting = 0
        self._last_free_at = self._clock() - self.low_idle_wait_s

    @contextmanager
    def acquire(self, priority: str = "high"):
        is_high = priority != "low"
        with self._cond:
            if is_high:
                self._high_waiting += 1
                try:
                    while self._busy:
                        self._cond.wait()
                finally:
                    self._high_waiting -= 1
                self._busy = True
                self._holder = "high"
            else:
                self._low_waiting += 1
                try:
                    while True:
                        while self._busy or self._high_waiting > 0:
                            self._cond.wait()
                        remaining = self.low_idle_wait_s - (self._clock() - self._last_free_at)
                        if remaining <= 0:
                            break
                        self._cond.wait(timeout=remaining)
                finally:
                    self._low_waiting -= 1
                self._busy = True
                self._holder = "low"
        try:
            yield
        finally:
            with self._cond:
                self._busy = False
                self._holder = None
                self._last_free_at = self._clock()
                self._cond.notify_all()

    def status(self) -> dict:
        obusy, oqlen = _ollama_queue_state()
        with self._cond:
            idle_s = 0.0 if self._busy else max(0.0, self._clock() - self._last_free_at)
            return {
                "busy": self._busy,
                "ollama_busy": bool(self._busy or obusy),
                "ollama_queue": oqlen,
                "holder": self._holder,
                "high_waiting": self._high_waiting,
                "low_waiting": self._low_waiting,
                "idle_s": round(idle_s, 3),
                "low_idle_wait_s": self.low_idle_wait_s,
            }


_OLLAMA_CACHE = {"at": 0.0, "busy": False, "queue": 0}


def _ollama_queue_state() -> tuple[bool, int]:
    """Check if Ollama on 127.0.0.1:11434 has any active/queued request (cached 1.5s)."""
    now = time.monotonic()
    if now - _OLLAMA_CACHE["at"] < 1.5:
        return bool(_OLLAMA_CACHE["busy"]), int(_OLLAMA_CACHE["queue"])
    busy, qlen = False, 0
    try:
        import subprocess
        r = subprocess.run(
            ["/noobia/common/bin/dushich-status", "--json"],
            capture_output=True, text=True, timeout=2.0, check=False,
        )
        if r.returncode == 0 and r.stdout.strip():
            line = json.loads(r.stdout).get("line") or []
            qlen = len(line)
            busy = qlen > 0
    except Exception:
        pass
    _OLLAMA_CACHE.update({"at": now, "busy": busy, "queue": qlen})
    return busy, qlen


ARBITER = GpuArbiter()


def _model_of(body: bytes) -> str:
    try:
        return str(json.loads(body).get("model") or "")
    except (ValueError, AttributeError):
        return ""


def resolve_model(path: str, requested) -> str | None:
    """The Ollama model a request may use, or None if it is not allowed."""
    if not isinstance(requested, str):
        return None
    if path == "/v1/embeddings" and requested == EMBED_MODEL:
        return EMBED_MODEL
    if requested in {MODEL_ALIAS, OLLAMA_MODEL, *LEGACY_MODEL_ALIASES}:
        return OLLAMA_MODEL
    return None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"  # Close-delimited bodies also support streamed replies.
    server_version = "NoobiaInference/1"

    def json_reply(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authorized(self) -> bool:
        supplied = self.headers.get("Authorization", "")
        expected = "Bearer " + KEY_FILE.read_text(encoding="utf-8").strip()
        return hmac.compare_digest(supplied, expected)

    def do_GET(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if path == "/gpu/status":
            self.json_reply(200, ARBITER.status())
            return
        if path == "/health":
            try:
                connection = HTTPConnection("127.0.0.1", 11434, timeout=3)
                connection.request("GET", "/api/version")
                response = connection.getresponse()
                healthy = response.status == 200
                response.read()
                connection.close()
            except (OSError, HTTPException):
                healthy = False
            self.json_reply(200 if healthy else 503,
                            {"status": "ok" if healthy else "unavailable"})
            return
        if not self.authorized():
            self.json_reply(401, {"error": "unauthorized"})
            return
        if path == "/v1/models":
            self.json_reply(200, {"object": "list", "data": [
                {"id": MODEL_ALIAS, "object": "model", "created": 0, "owned_by": "noobia"}
            ]})
        elif path in {f"/v1/models/{name}" for name in {MODEL_ALIAS, *LEGACY_MODEL_ALIASES}}:
            self.json_reply(200, {"id": path.removeprefix("/v1/models/"), "object": "model",
                                  "created": 0, "owned_by": "noobia"})
        else:
            self.json_reply(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if not self.authorized():
            self.json_reply(401, {"error": "unauthorized"})
            return
        if path not in ALLOWED_POST:
            self.json_reply(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self.json_reply(411, {"error": "Content-Length required"})
            return
        if length < 0 or length > MAX_BODY:
            self.json_reply(413, {"error": "request too large"})
            return
        try:
            data = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeDecodeError):
            self.json_reply(400, {"error": "invalid JSON"})
            return
        model = resolve_model(path, data.get("model")) if isinstance(data, dict) else None
        if model is None:
            self.json_reply(400, {"error": "unknown model"})
            return
        data["model"] = model
        body = json.dumps(data, separators=(",", ":")).encode("utf-8")
        needs_gpu = path in GPU_INFERENCE_PATHS
        req_priority = "low" if self.headers.get("X-Noobia-Priority", "").strip().lower() == "low" else "high"
        if needs_gpu:
            with ARBITER.acquire(req_priority):
                self._forward_post(path, body)
        else:
            self._forward_post(path, body)

    def _forward_post(self, path: str, body: bytes) -> None:
        connection = HTTPConnection("127.0.0.1", 11434, timeout=300)
        headers_sent = False
        started, tail, status = time.monotonic(), b"", 0
        try:
            connection.request("POST", path, body=body,
                               headers={"Content-Type": "application/json"})
            response = connection.getresponse()
            status = response.status
            self.send_response(response.status)
            self.send_header("Content-Type", response.getheader("Content-Type", "application/json"))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            headers_sent = True
            while chunk := response.read1(65536):
                tail = (tail + chunk)[-usage_ledger.TAIL:]
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass  # Client disconnected during a streamed response.
        except (OSError, HTTPException):
            if not headers_sent and not self.wfile.closed:
                try:
                    self.json_reply(502, {"error": "Ollama unavailable"})
                except (BrokenPipeError, ConnectionResetError):
                    pass
        finally:
            connection.close()
            if path in GPU_INFERENCE_PATHS:
                usage_ledger.record(self.client_address[0], path, _model_of(body), status, tail,
                                    time.monotonic() - started)


class DushichOllamaHandler(BaseHTTPRequestHandler):
    """Loopback-only Ollama-compatible proxy for Dushich (low-priority GPU lane).

    Metadata endpoints pass straight through to 127.0.0.1:11434; generation endpoints
    queue through ARBITER.acquire('low') so Lynx always gets first claim on the GPU.
    """
    protocol_version = "HTTP/1.0"
    server_version = "NoobiaDushichQueue/1"

    def json_reply(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _proxy(self, method: str) -> None:
        path = urlsplit(self.path).path
        if method == "GET" and path == "/gpu/status":
            self.json_reply(200, ARBITER.status())
            return
        body = None
        if method in ("POST", "PUT", "PATCH"):
            raw_len = self.headers.get("Content-Length")
            if raw_len is not None:
                try:
                    length = int(raw_len)
                except ValueError:
                    self.json_reply(400, {"error": "invalid Content-Length"})
                    return
                if length < 0 or length > MAX_BODY:
                    self.json_reply(413, {"error": "request too large"})
                    return
                body = self.rfile.read(length) if length else b""
            else:
                body = b""
        needs_gpu = method == "POST" and path in GPU_INFERENCE_PATHS
        if needs_gpu:
            with ARBITER.acquire("low"):
                self._forward(method, body)
        else:
            self._forward(method, body)

    def _forward(self, method: str, body: bytes | None) -> None:
        connection = HTTPConnection("127.0.0.1", 11434, timeout=600)
        headers_sent = False
        try:
            fwd_headers = {}
            ctype = self.headers.get("Content-Type")
            if ctype:
                fwd_headers["Content-Type"] = ctype
            connection.request(method, self.path, body=body, headers=fwd_headers)
            response = connection.getresponse()
            self.send_response(response.status)
            for hdr in ("Content-Type", "Cache-Control"):
                val = response.getheader(hdr)
                if val:
                    self.send_header(hdr, val)
            if not response.getheader("Cache-Control"):
                self.send_header("Cache-Control", "no-store")
            self.end_headers()
            headers_sent = True
            while chunk := response.read1(65536):
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (OSError, HTTPException):
            if not headers_sent and not self.wfile.closed:
                try:
                    self.json_reply(502, {"error": "Ollama unavailable"})
                except (BrokenPipeError, ConnectionResetError):
                    pass
        finally:
            connection.close()

    def do_GET(self) -> None:  # noqa: N802
        self._proxy("GET")

    def do_HEAD(self) -> None:  # noqa: N802
        self._proxy("HEAD")

    def do_POST(self) -> None:  # noqa: N802
        self._proxy("POST")

    def do_DELETE(self) -> None:  # noqa: N802
        self._proxy("DELETE")


def warm_model() -> None:
    """Load the one local model before advertising the LAN endpoint."""
    body = json.dumps({"model": OLLAMA_MODEL, "prompt": "", "stream": False,
                       "keep_alive": -1, "options": {"num_predict": 0}}).encode("utf-8")
    for _ in range(30):
        connection = HTTPConnection("127.0.0.1", 11434, timeout=120)
        try:
            connection.request("POST", "/api/generate", body=body,
                               headers={"Content-Type": "application/json"})
            response = connection.getresponse()
            response.read()
            if response.status == 200:
                return
        except (OSError, HTTPException):
            pass
        finally:
            connection.close()
        time.sleep(1)
    raise RuntimeError("Ollama model could not be warmed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--dushich-port", type=int, default=11435,
                        help="Loopback low-priority Ollama proxy port for Dushich (0 to disable)")
    parser.add_argument("--loopback-only", action="store_true")
    args = parser.parse_args()
    warm_model()
    hosts = ["127.0.0.1"] if args.loopback_only else ["127.0.0.1", "192.168.100.106"]
    servers = [ThreadingHTTPServer((host, args.port), Handler) for host in hosts]
    if args.dushich_port > 0:
        servers.append(ThreadingHTTPServer(("127.0.0.1", args.dushich_port), DushichOllamaHandler))
    for server in servers[1:]:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    servers[0].serve_forever()


if __name__ == "__main__":
    main()
