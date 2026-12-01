#!/usr/bin/env python3
"""nexus-web: Nexus's one web service (port 112) — hub, Ollama view, and Aigel.

One port for Nexus's pages instead of one per page:

    /                 hub: pages, Noobs online (from the contact book), and
                      every running Noobia service
    /api/v1/presence  the hub's Noobs and services (JSON, refreshed every 30 s)
    /ollama           Ollama view: models, Ollama's line per agent, GPU, history
    /api/v1/ollama    the Ollama view's data (JSON, refreshed every 2 s)
    /aigel            Aigel's page (her web page, unchanged)
    everything else   Aigel's intake and API, unchanged (/api/v1/chunk,
                      /api/v1/status, /api/v1/chat, /api/v1/hearing, ...)

Aigel's intake keeps its address, so Lynx and other hosts need no change.
The service builds Aigel exactly as aigel/service/aigel_intake.py's main()
does (same hosts, state, thinker, log, chat token, reply-auth switch) and
subclasses her request handler, so her behaviour is hers, not a copy.

    nexus_web.py --port 112 --hosts FILE --state FILE --chat-token TOKEN
    nexus_web.py --port 18112 --no-aigel        # hub + Ollama only (testing)
"""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(NOOBIA / "aigel/service"))

import ollama_stats  # noqa: E402
import presence  # noqa: E402

PAGES = {"/": "hub.html", "/ollama": "ollama.html"}


def read_page(name: str) -> bytes:
    return (HERE / "pages" / name).read_bytes()


def make_handler(sampler: ollama_stats.Sampler, aigel=None, people=None):
    """aigel: (intake, web, require_signed_agent_replies) or None for no Aigel."""
    if aigel is not None:
        import aigel_intake
        intake, web, signed = aigel
        base = aigel_intake.make_handler(intake, web, require_signed_agent_replies=signed)
    else:
        intake = web = None
        base = BaseHTTPRequestHandler

    class Handler(base):
        server_version = "Nexus/1.0"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        def _reply(self, code: int, body: bytes, kind: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._reply(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                        "application/json; charset=utf-8")

        def do_GET(self):  # noqa: N802
            path = self.path.split("?")[0]
            if path in ("/aigel", "/aigel/"):
                if web is None:
                    self._json(404, {"error": "Aigel is not part of this server"})
                else:
                    self._reply(200, web.page(), "text/html; charset=utf-8")
                return
            if path in ("/ollama/", "/hub"):
                self.send_response(301)
                self.send_header("Location", "/ollama" if path == "/ollama/" else "/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if path in PAGES:
                self._reply(200, read_page(PAGES[path]), "text/html; charset=utf-8")
                return
            if path == "/api/v1/ollama":
                self._json(200, sampler.current())
                return
            if path == "/api/v1/presence":
                self._json(200, people.current() if people else {"ready": False})
                return
            if path == "/api/v1/nexus":
                self._json(200, {"service": "nexus-web", "aigel": web is not None,
                                 "pages": ["/", "/ollama"] + (["/aigel"] if web else [])})
                return
            if base is BaseHTTPRequestHandler:
                self._json(404, {"error": "not found"})
                return
            super().do_GET()

        def do_POST(self):  # noqa: N802
            if base is BaseHTTPRequestHandler:
                self._json(404, {"error": "not found"})
                return
            super().do_POST()

    return Handler


def build_aigel(args):
    """Aigel built exactly as aigel_intake.main() builds her."""
    import aigel_intake
    from aigel_log import ViewLogger
    from aigel_think import AigelThinker
    from aigel_web import AigelWeb

    hosts = aigel_intake.load_host_registry(args.hosts)
    log = ViewLogger("noobia-aigel", file_dir=args.view_dir, force_file=args.force_file_log)
    intake = aigel_intake.AigelIntake(AigelThinker(), hosts, log=log, state_file=args.state)
    web = AigelWeb(intake, log, chat_token=args.chat_token or None)
    signed = Path(aigel_intake.REPLY_AUTH_SWITCH).exists()
    return (intake, web, signed), log, hosts


def main() -> int:
    ap = argparse.ArgumentParser(description="nexus-web: Nexus hub, Ollama view, and Aigel on one port")
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=112)
    ap.add_argument("--no-aigel", action="store_true", help="serve only the hub and the Ollama view")
    ap.add_argument("--chat-token", default=os.environ.get("AIGEL_CHAT_TOKEN"))
    ap.add_argument("--hosts", default=str(NOOBIA / "aigel/private/intake_hosts.json"))
    ap.add_argument("--state", default=str(NOOBIA / "aigel/private/intake_state.json"))
    ap.add_argument("--view-dir", default=None)
    ap.add_argument("--force-file-log", action="store_true")
    args = ap.parse_args()

    aigel = None
    if not args.no_aigel:
        try:
            aigel, log, hosts = build_aigel(args)
        except ValueError as exc:
            print(f"nexus-web: Aigel: {exc}")
            return 2
    sampler = ollama_stats.Sampler().start()
    people = presence.PresenceSampler().start()
    httpd = ThreadingHTTPServer((args.bind, args.port), make_handler(sampler, aigel, people))
    httpd.daemon_threads = True
    if aigel is not None:
        log.write(f"aigel intake listening on {args.bind}:{args.port} (nexus-web) hosts={sorted(hosts)}")
    print(f"nexus-web: listening on http://{args.bind}:{args.port} "
          f"(aigel {'on' if aigel else 'off'})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        sampler.stop()
        people.stop()
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
