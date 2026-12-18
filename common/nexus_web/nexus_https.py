#!/usr/bin/env python3
"""HTTPS on Nexus :112; Argus requires a verified browser certificate.

Legacy machine API requests over HTTP remain available during migration.
Browser HTTP requests redirect to HTTPS on the same port.
"""

from __future__ import annotations

import argparse
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import socket
import ssl
from urllib.parse import urlsplit

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
CERTS = NOOBIA / "argus/private/web_tls"


# Who may read /api/v1/wall (live terminals): loopback, Nexus, Argus's Pi (contact book addresses).
WALL_CLIENTS = {"127.0.0.1", "::1", "192.168.100.106", "192.168.100.105"}

class MixedHTTPServer(ThreadingHTTPServer):
    def __init__(self, address, handler, context):
        super().__init__(address, handler)
        self.context = context

    def process_request_thread(self, request, client_address):
        # Inspect the first bytes inside the worker, so an idle socket cannot
        # stall the accept loop for every other browser and machine client.
        try:
            request.settimeout(10)
            prefix = request.recv(3, socket.MSG_PEEK)
            if prefix.startswith(b"\x16\x03"):
                request = self.context.wrap_socket(request, server_side=True)
            request.settimeout(645)
            self.finish_request(request, client_address)
        except (OSError, ssl.SSLError):
            pass
        except Exception:
            self.handle_error(request, client_address)
        finally:
            self.shutdown_request(request)


class Handler(BaseHTTPRequestHandler):
    server_version = "NexusHTTPS/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _reply(self, status, body, kind="text/plain; charset=utf-8", location=None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if location:
            self.send_header("Location", location)
        self.end_headers()
        self.wfile.write(body)

    def _proxy(self):
        path = urlsplit(self.path).path
        secure = isinstance(self.connection, ssl.SSLSocket)
        if not secure and self.command == "GET" and not (path.startswith("/api/") or path.startswith("/dushich/")):
            host = self.headers.get("Host", "192.168.100.106:112").split(":", 1)[0]
            if host not in ("192.168.100.106", "localhost", "127.0.0.1"):
                host = "192.168.100.106"
            self.send_response(308)
            self.send_header("Location", "https://" + host + ":112" + self.path)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path.startswith("/api/v1/wall"):
            # The wall shows the Noobs' live terminals: only Argus's Pi (its screen) and Nexus.
            if self.client_address[0].removeprefix("::ffff:") not in WALL_CLIENTS:
                self._reply(403, b"The Noobia wall is shown only on Argus's screen and Nexus")
                return
        if path in ("/argus", "/letters") or path.startswith(("/api/v1/argus/", "/api/v1/rose/")):
            if not secure or not self.connection.getpeercert():
                self._reply(403, b"Argus requires HTTPS and a browser certificate")
                return
            if self.command == "POST":
                origin = self.headers.get("Origin")
                host = self.headers.get("Host", "")
                if origin and origin != "https://" + host:
                    self._reply(403, b"Cross-origin Argus requests are denied")
                    return
                if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
                    self._reply(415, b"Argus chat requires JSON")
                    return
        size = 0
        if self.command in ("POST", "PUT", "PATCH"):
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                size = 0
            if not 0 <= size <= 1024 * 1024:
                self._reply(413, b"Request too large")
                return
        body = self.rfile.read(size) if size else None
        conn = HTTPConnection("127.0.0.1", self.server.backend_port,
                              timeout=640 if path in ("/api/v1/argus/chat", "/api/v1/argus/new") else 30)
        try:
            headers = {"Host": "127.0.0.1:18112"}
            for name in ("Content-Type", "Authorization", "Accept", "X-Noobia-Signature"):
                value = self.headers.get(name)
                if value:
                    headers[name] = value
            conn.request(self.command, self.path, body=body, headers=headers)
            response = conn.getresponse()
            data = response.read(4 * 1024 * 1024 + 1)
            if len(data) > 4 * 1024 * 1024:
                self._reply(502, b"Upstream response too large")
            else:
                self._reply(response.status, data,
                            response.getheader("Content-Type", "application/octet-stream"),
                            response.getheader("Location"))
        except OSError:
            self._reply(502, b"Nexus web service unavailable")
        finally:
            conn.close()

    def do_GET(self):  # noqa: N802
        self._proxy()

    def do_POST(self):  # noqa: N802
        self._proxy()

    def do_OPTIONS(self):  # noqa: N802
        self._proxy()

    def do_DELETE(self):  # noqa: N802
        self._proxy()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=112)
    parser.add_argument("--backend-port", type=int, default=18112)
    parser.add_argument("--cert-dir", type=Path, default=CERTS)
    args = parser.parse_args()
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(args.cert_dir / "server.crt", args.cert_dir / "server.key")
    context.load_verify_locations(cafile=args.cert_dir / "ca.crt")
    context.verify_mode = ssl.CERT_OPTIONAL
    server = MixedHTTPServer((args.bind, args.port), Handler, context)
    server.backend_port = args.backend_port
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
