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
import secrets
import select
import socket
import sys
import threading
import time
from urllib.parse import urlsplit

import usage_ledger

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "autonomy"))
from contacts import get as contact_get  # noqa: E402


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
LOW_PRIORITY_IDLE_WAIT_S = 0.5
DEFAULT_TICKET_TTL_S = 30.0
CLIENT_DISCONNECT_POLL_S = 0.25


def priority_for_client(client_ip: str, requested: str = "high") -> str:
    """Lynx precedes other Noobs; Dushich remains in the low lane.

    Use the contact book as the one source of addresses. An HTTP priority
    header can request low service but cannot claim Lynx's lane.
    """
    if requested == "low":
        return "low"
    lynx = contact_get("Lynx")
    if client_ip == "10.77.241.2" or (lynx and lynx.get("ip") == client_ip):
        return "lynx"
    return "high"


def enable_tcp_keepalive(sock: socket.socket, idle_s: int = 15, intvl_s: int = 5, count: int = 3) -> None:
    """Enable TCP keepalive on accepted sockets so silent Wi-Fi drops surface in ~30s."""
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if hasattr(socket, "TCP_KEEPIDLE"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, idle_s)
        if hasattr(socket, "TCP_KEEPINTVL"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, intvl_s)
        if hasattr(socket, "TCP_KEEPCNT"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, count)
    except OSError:
        pass


def _client_socket_closed(client_sock: socket.socket) -> bool:
    """Return True if the client closed its half of the TCP connection (CLOSE-WAIT / RST)."""
    try:
        fd = client_sock.fileno()
    except (OSError, ValueError):
        return True
    if fd < 0:
        return True
    poller = select.poll()
    rdhup = getattr(select, "POLLRDHUP", 0)
    poller.register(fd, select.POLLIN | select.POLLERR | select.POLLHUP | rdhup)
    events = poller.poll(0)
    if not events:
        return False
    _, mask = events[0]
    if mask & (select.POLLERR | select.POLLHUP | rdhup):
        return True
    if mask & select.POLLIN:
        try:
            peek = client_sock.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT)
            return peek == b""
        except BlockingIOError:
            return False
        except OSError:
            return True
    return False


def _abort_upstream(upstream_conn: HTTPConnection) -> None:
    """Force-unblock a blocking upstream HTTPConnection to Ollama."""
    sock = getattr(upstream_conn, "sock", None)
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass
    try:
        upstream_conn.close()
    except OSError:
        pass


@contextmanager
def abort_on_client_disconnect(client_sock: socket.socket | None,
                               upstream_conn: HTTPConnection,
                               poll_s: float = CLIENT_DISCONNECT_POLL_S):
    """Cancel an in-flight Ollama request if the LAN client drops mid-generation."""
    if client_sock is None:
        yield
        return
    stop = threading.Event()

    def _watch() -> None:
        while not stop.wait(poll_s):
            if _client_socket_closed(client_sock):
                _abort_upstream(upstream_conn)
                return

    watcher = threading.Thread(target=_watch, name="client-disconnect-watch", daemon=True)
    watcher.start()
    try:
        yield
    finally:
        stop.set()
        watcher.join(timeout=1.0)


class GpuArbiter:
    """Three-lane GPU arbiter in front of Ollama with ticket-then-fetch support.

    - Lynx queue ('lynx'): goes next when GPU frees, ahead of Argus.
    - Other Noobs ('high'): goes before Dushich when Lynx is not waiting.
    - Secondary queue ('low'): Dushich coding / solo / mirrors. Goes immediately when Priority is empty.
    - Tickets: a caller may reserve its turn via reserve_ticket() while continuing to accumulate
      fresh senses, then redeem the ticket via X-Noobia-Ticket on /v1/responses with zero extra wait.
      Unredeemed tickets auto-expire after ttl_s so a crashed caller can never deadlock the GPU.
    """

    def __init__(self, low_idle_wait_s: float = LOW_PRIORITY_IDLE_WAIT_S,
                 clock=time.monotonic, external_busy=None,
                 external_poll_s: float = 1.0,
                 external_max_wait_s: float = 60.0) -> None:
        self.low_idle_wait_s = float(low_idle_wait_s)
        self._clock = clock
        self._external_busy = external_busy
        self._external_poll_s = max(0.01, float(external_poll_s))
        self._external_max_wait_s = max(0.0, float(external_max_wait_s))
        self._cond = threading.Condition()
        self._busy = False
        self._holder: str | None = None
        self._slot_gen = 0
        self._ticket: str | None = None
        self._ticket_expires: float = 0.0
        self._lynx_waiting = 0
        self._high_waiting = 0
        self._low_waiting = 0
        self._last_free_at = self._clock() - self.low_idle_wait_s
        self._last_priority_free_at = self._last_free_at

    def _expire_stale_ticket_locked(self) -> None:
        if self._ticket is not None and self._clock() >= self._ticket_expires:
            prev_holder = self._holder
            self._busy = False
            self._holder = None
            self._ticket = None
            self._ticket_expires = 0.0
            now = self._clock()
            self._last_free_at = now
            if prev_holder in ("lynx", "high"):
                self._last_priority_free_at = now
            self._cond.notify_all()

    def _wait_for_slot_locked(self, priority: str) -> None:
        if priority == "lynx":
            self._lynx_waiting += 1
            try:
                while True:
                    self._expire_stale_ticket_locked()
                    if not self._busy:
                        break
                    timeout = max(0.01, self._ticket_expires - self._clock()) if self._ticket else None
                    self._cond.wait(timeout=timeout)
            finally:
                self._lynx_waiting -= 1
            self._busy = True
            self._holder = "lynx"
            self._slot_gen += 1
        elif priority != "low":
            self._high_waiting += 1
            try:
                while True:
                    self._expire_stale_ticket_locked()
                    if not self._busy and self._lynx_waiting == 0:
                        break
                    timeout = max(0.01, self._ticket_expires - self._clock()) if self._ticket else None
                    self._cond.wait(timeout=timeout)
            finally:
                self._high_waiting -= 1
            self._busy = True
            self._holder = "high"
            self._slot_gen += 1
        else:
            self._low_waiting += 1
            try:
                while True:
                    while True:
                        self._expire_stale_ticket_locked()
                        if not self._busy and self._lynx_waiting == 0 and self._high_waiting == 0:
                            break
                        timeout = max(0.01, self._ticket_expires - self._clock()) if self._ticket else None
                        self._cond.wait(timeout=timeout)
                    remaining = self.low_idle_wait_s - (self._clock() - self._last_priority_free_at)
                    if remaining <= 0:
                        break
                    self._cond.wait(timeout=remaining)
            finally:
                self._low_waiting -= 1
            self._busy = True
            self._holder = "low"
            self._slot_gen += 1

    def _release_locked(self) -> None:
        prev_holder = self._holder
        self._busy = False
        self._holder = None
        self._ticket = None
        self._ticket_expires = 0.0
        now = self._clock()
        self._last_free_at = now
        if prev_holder in ("lynx", "high"):
            self._last_priority_free_at = now
        self._cond.notify_all()

    def reserve_ticket(self, priority: str = "high", ttl_s: float = DEFAULT_TICKET_TTL_S) -> str:
        """Wait in the priority or secondary queue, then reserve the GPU slot with a one-use ticket.

        If an external_busy probe is configured (e.g. direct-11434 Ollama check), hold the
        internal arbiter slot so secondary callers cannot jump ahead while waiting briefly for
        any direct-11434 caller to finish before issuing the ticket.
        """
        with self._cond:
            self._wait_for_slot_locked(priority)
            my_gen = self._slot_gen
        if self._external_busy is not None:
            try:
                deadline = self._clock() + self._external_max_wait_s
                while self._clock() < deadline:
                    try:
                        if not self._external_busy():
                            break
                    except Exception:
                        break
                    time.sleep(min(self._external_poll_s, max(0.01, deadline - self._clock())))
            except BaseException:
                with self._cond:
                    if self._busy and self._slot_gen == my_gen:
                        self._release_locked()
                raise
        with self._cond:
            if not self._busy or self._slot_gen != my_gen:
                self._wait_for_slot_locked(priority)
            ticket = secrets.token_hex(16)
            self._ticket = ticket
            self._ticket_expires = self._clock() + max(1.0, float(ttl_s))
            return ticket

    def release_ticket(self, ticket_id: str) -> bool:
        """Release an unredeemed ticket immediately."""
        if not ticket_id:
            return False
        with self._cond:
            self._expire_stale_ticket_locked()
            if self._ticket and hmac.compare_digest(self._ticket, ticket_id):
                self._release_locked()
                return True
            return False

    @contextmanager
    def acquire(self, priority: str = "high"):
        with self._cond:
            self._wait_for_slot_locked(priority)
        try:
            yield
        finally:
            with self._cond:
                self._release_locked()

    @contextmanager
    def redeem_or_acquire(self, ticket_id: str | None, priority: str = "high"):
        """If ticket_id matches the active reservation, take ownership immediately; else acquire."""
        redeemed = False
        if ticket_id:
            with self._cond:
                self._expire_stale_ticket_locked()
                if self._ticket and hmac.compare_digest(self._ticket, ticket_id):
                    self._ticket = None
                    self._ticket_expires = 0.0
                    redeemed = True
        if redeemed:
            try:
                yield
            finally:
                with self._cond:
                    self._release_locked()
        else:
            with self.acquire(priority):
                yield

    def status(self) -> dict:
        obusy, oqlen = _ollama_queue_state()
        with self._cond:
            self._expire_stale_ticket_locked()
            idle_s = 0.0 if self._busy else max(0.0, self._clock() - self._last_free_at)
            return {
                "busy": self._busy,
                "ollama_busy": bool(self._busy or obusy),
                "ollama_queue": oqlen,
                "holder": self._holder,
                "ticket_reserved": self._ticket is not None,
                "lynx_waiting": self._lynx_waiting,
                "high_waiting": self._high_waiting,
                "low_waiting": self._low_waiting,
                "idle_s": round(idle_s, 3),
                "low_idle_wait_s": self.low_idle_wait_s,
            }


_OLLAMA_CACHE = {"at": 0.0, "busy": False, "queue": 0}


def _ollama_queue_state(max_age_s: float = 1.5) -> tuple[bool, int]:
    """Check if Ollama on 127.0.0.1:11434 has any active/queued request."""
    now = time.monotonic()
    if now - _OLLAMA_CACHE["at"] < max_age_s:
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


ARBITER = GpuArbiter(external_busy=lambda: _ollama_queue_state(max_age_s=0.5)[0])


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

    def do_DELETE(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if not self.authorized():
            self.json_reply(401, {"error": "unauthorized"})
            return
        if path.startswith("/gpu/ticket/"):
            tid = path.removeprefix("/gpu/ticket/").strip()
            released = ARBITER.release_ticket(tid)
            self.json_reply(200, {"ok": True, "released": released})
            return
        self.json_reply(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if not self.authorized():
            self.json_reply(401, {"error": "unauthorized"})
            return
        if path == "/gpu/ticket":
            raw_len = self.headers.get("Content-Length")
            req_priority = "low" if self.headers.get("X-Noobia-Priority", "").strip().lower() == "low" else "high"
            ttl_s = DEFAULT_TICKET_TTL_S
            if raw_len:
                try:
                    n = int(raw_len)
                    if 0 < n <= 4096:
                        body_obj = json.loads(self.rfile.read(n))
                        if isinstance(body_obj, dict):
                            if str(body_obj.get("priority", "")).lower() == "low":
                                req_priority = "low"
                            if isinstance(body_obj.get("ttl_s"), (int, float)):
                                ttl_s = max(5.0, min(60.0, float(body_obj["ttl_s"])))
                except (ValueError, UnicodeDecodeError):
                    pass
            req_priority = priority_for_client(self.client_address[0], req_priority)
            ticket = ARBITER.reserve_ticket(req_priority, ttl_s=ttl_s)
            try:
                readable, _, _ = select.select([self.connection], [], [], 0)
                if readable and self.connection.recv(1, socket.MSG_PEEK) == b"":
                    ARBITER.release_ticket(ticket)
                    return
                self.json_reply(200, {"ok": True, "ticket": ticket, "priority": req_priority, "ttl_s": ttl_s})
                self.wfile.flush()
            except OSError:
                ARBITER.release_ticket(ticket)
                raise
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
        req_priority = priority_for_client(self.client_address[0], req_priority)
        ticket_hdr = self.headers.get("X-Noobia-Ticket", "").strip() or None
        if needs_gpu:
            with ARBITER.redeem_or_acquire(ticket_hdr, req_priority):
                self._forward_post(path, body)
        else:
            self._forward_post(path, body)

    def _forward_post(self, path: str, body: bytes) -> None:
        enable_tcp_keepalive(self.connection)
        connection = HTTPConnection("127.0.0.1", 11434, timeout=300)
        headers_sent = False
        started, tail, status = time.monotonic(), b"", 0
        try:
            with abort_on_client_disconnect(self.connection, connection):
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
                                    time.monotonic() - started, kind="lan")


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
        enable_tcp_keepalive(self.connection)
        path = urlsplit(self.path).path
        track = method == "POST" and path in GPU_INFERENCE_PATHS
        caller_client, caller_kind = (
            usage_ledger.classify_local_port(self.client_address[1], self.server.server_address[1])
            if track else ("Dushich", "")
        )
        connection = HTTPConnection("127.0.0.1", 11434, timeout=600)
        headers_sent = False
        started, tail, status = time.monotonic(), b"", 0
        try:
            fwd_headers = {}
            ctype = self.headers.get("Content-Type")
            if ctype:
                fwd_headers["Content-Type"] = ctype
            with abort_on_client_disconnect(self.connection, connection):
                connection.request(method, self.path, body=body, headers=fwd_headers)
                response = connection.getresponse()
                status = response.status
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
                    if track:
                        tail = (tail + chunk)[-usage_ledger.TAIL:]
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
            if track:
                usage_ledger.record(caller_client, path, _model_of(body or b""), status, tail,
                                    time.monotonic() - started, kind=caller_kind)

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


def serve_lark_door(port: int) -> None:
    address = ("10.77.241.3", port)
    reported_error = False
    while True:
        try:
            server = ThreadingHTTPServer(address, Handler)
        except OSError as error:
            if not reported_error:
                print(f"Lark Door inference bind failed, retrying: {error}", file=sys.stderr, flush=True)
                reported_error = True
            time.sleep(5)
        else:
            with server:
                print(f"Lark Door inference listening on {address[0]}:{port}", flush=True)
                server.serve_forever()
            return


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--dushich-port", type=int, default=11435,
                        help="Loopback low-priority Ollama proxy port for Dushich (0 to disable)")
    parser.add_argument("--loopback-only", action="store_true")
    parser.add_argument("--lark-door", action="store_true",
                        help="also listen on the firewalled Lark Door interface")
    args = parser.parse_args()
    warm_model()
    hosts = ["127.0.0.1"] if args.loopback_only else ["127.0.0.1", "192.168.100.106"]
    servers = [ThreadingHTTPServer((host, args.port), Handler) for host in hosts]
    if args.dushich_port > 0:
        servers.append(ThreadingHTTPServer(("127.0.0.1", args.dushich_port), DushichOllamaHandler))
    for server in servers[1:]:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    if args.lark_door:
        threading.Thread(target=serve_lark_door, args=(args.port,), daemon=True).start()
    servers[0].serve_forever()


if __name__ == "__main__":
    main()
