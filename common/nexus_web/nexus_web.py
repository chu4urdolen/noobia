#!/usr/bin/env python3
"""nexus-web backend (loopback :18112) — hub, Ollama, Aigel, Argus, Senses.

One port for Nexus's pages instead of one per page:

    /                    hub: pages, Noobs online (from the contact book), Nexus
                         health, boots and resets, disks, open ports, services,
                         recent work
    /ollama              Ollama view: Ollama's line per agent, GPU, models, history
    /letters             Letters to and from Rose, carried by Tom (common/rose_post)
    /argus               Argus chat and historian records
    /api/v1/argus/...    Key-authenticated SSH tunnel to Argus bridge
    /aigel               Aigel's page (hers, unchanged)
    /tom                 what needs Tom's hands (common/for_tom, command for-tom)
    /senses              the Senses & Tools manager (aigel/gui, unchanged; was :5055)
    /noob/<name>         one page per Noob: tools, senses, and continuity (journal,
                         notes, life story, read live from their machine while online)
    /api/v1/noob/<name>  that page's data (JSON, cached 60 s)
    /composer, /composer/<run>    Rose's composer: listen, and mark the beats by ear beside the machine's
    /projects, /projects/<name>   Noobia's projects from forge memory: spec, notes, paths
    /api/v1/projects, /api/v1/projects/<name>   their data (JSON, cached 30 s)
    /api/v1/presence     the hub's Noobs and services (JSON, every 30 s)
    /api/v1/host         the hub's health, ports, boots, disks, work (JSON, every 5 s)
    /api/v1/ollama       the Ollama view's data (JSON, every 2 s)
    /wall                the status screen on Argus's monitor: machines, conversations,
                         Forge talk, Council, notes, GitHub code, Argus's ledger
    /api/v1/wall, /api/v1/wall/git, /api/v1/wall/file   its data (gateway: Argus's Pi and Nexus only)
    /api/noobs, /api/noob/...   the Senses manager's API, unchanged
    /static/nexus.css, /static/charts.js   shared look and charts
    everything else      Aigel's intake and API, unchanged (/api/v1/chunk,
                         /api/v1/status, /api/v1/chat, /api/v1/hearing, ...)

Aigel's intake keeps its address, so Lynx and other hosts need no change.
Aigel is built exactly as aigel/service/aigel_intake.py's main() builds her,
and the handler inherits both her request handler and the Senses manager's,
so their behaviour is theirs, not a copy.

    nexus_web.py --port 112 --hosts FILE --state FILE --chat-token TOKEN
    nexus_web.py --port 18112 --no-aigel --no-senses     # pages only (testing)
"""

from __future__ import annotations

import argparse
import argus_bridge  # noqa: E402
import iris_bridge  # noqa: E402
import ipaddress
import importlib.util
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import urllib.parse as url_parse
import sqlite3
import sys
import threading

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(NOOBIA / "aigel/service"))

import host_stats  # noqa: E402
import noob_profile  # noqa: E402
import ollama_stats  # noqa: E402
import presence  # noqa: E402
import projects  # noqa: E402
import ups_stats  # noqa: E402
sys.path.insert(0, str(NOOBIA / "common/services"))
import nexus_power_watch  # noqa: E402
import wall  # noqa: E402
sys.path.insert(0, str(NOOBIA / "common/rose_post"))
import rose_post  # noqa: E402
sys.path.insert(0, str(NOOBIA / "rose/rose_composer"))
import readings  # noqa: E402
sys.path.insert(0, str(NOOBIA / "common/for_tom"))
import for_tom  # noqa: E402

PAGES = {"/": "hub.html", "/ollama": "ollama.html", "/argus": "argus.html", "/letters": "letters.html", "/wall": "wall.html", "/tom": "tom.html"}
STATIC = {"/static/nexus.css": ("nexus.css", "text/css; charset=utf-8"),
          "/static/charts.js": ("charts.js", "text/javascript; charset=utf-8")}
SENSES_API = re.compile(r"^/api/(noobs$|noob/)")


def read_page(name: str) -> bytes:
    return (HERE / "pages" / name).read_bytes()


def load_senses():
    """The Senses & Tools manager's handler class (aigel/gui/server.py), or None."""
    path = NOOBIA / "aigel/gui/server.py"
    spec = importlib.util.spec_from_file_location("senses_gui_server", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.SensesGUIHandler


def make_handler(sampler, aigel=None, people=None, host=None, senses=None, profiles=None, board=None, work=None, ups=None):
    """aigel: (intake, web, require_signed_agent_replies) or None; senses: handler class or None."""
    bases = []
    web = None
    if aigel is not None:
        import aigel_intake
        intake, web, signed = aigel
        bases.append(aigel_intake.make_handler(intake, web, require_signed_agent_replies=signed))
    if senses is not None:
        bases.append(senses)
    has_aigel = aigel is not None
    work = work or projects.Projects()
    if not bases:
        bases.append(BaseHTTPRequestHandler)

    class Handler(*bases):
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

        def _argus_local(self, write=False):
            """Only a local browser or an SSH-forwarded connection may use Argus."""
            try:
                local_peer = ipaddress.ip_address(self.client_address[0]).is_loopback
            except ValueError:
                local_peer = False
            host = self.headers.get("Host", "").lower()
            local_host = host.split(":", 1)[0] in ("localhost", "127.0.0.1")
            origin = self.headers.get("Origin")
            return local_peer and local_host and (not write or not origin or origin == "http://" + host)

        def _argus_auth(self, write=False):
            if not self._argus_local(write):
                self._json(403, {"error": "Open Argus through the HTTPS certificate gateway"})
                return False
            return True

        def _senses(self, method: str, path: str) -> bool:
            """Hand Senses manager paths to its own handler; True when handled."""
            if senses is None:
                return False
            if path in ("/senses", "/senses/"):
                if method != "GET":
                    return False
                self.path = "/"
                senses.do_GET(self)
                return True
            if SENSES_API.match(path):
                getattr(senses, f"do_{method}")(self)
                return True
            return False

        def _dushich(self, method: str, path: str) -> bool:
            if not (path == "/dushich" or path.startswith("/dushich/")):
                return False
            import urllib.error, urllib.request
            sub = self.path[len("/dushich"):] or "/health"
            if not sub.startswith("/"):
                sub = "/" + sub
            body = None
            if method == "POST":
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    n = 0
                body = self.rfile.read(max(0, min(n, 32768))) if n > 0 else b""
            hdrs = {}
            for k in ("Authorization", "Content-Type", "Accept"):
                v = self.headers.get(k)
                if v:
                    hdrs[k] = v
            req = urllib.request.Request(f"http://127.0.0.1:5055{sub}", data=body, headers=hdrs, method=method)
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    self._reply(resp.status, resp.read(), resp.headers.get("Content-Type", "application/json"))
            except urllib.error.HTTPError as exc:
                self._reply(exc.code, exc.read(), exc.headers.get("Content-Type", "application/json"))
            except OSError as exc:
                self._json(502, {"ok": False, "error": f"dushich helper unavailable: {exc}"})
            return True

        def do_GET(self):  # noqa: N802
            path = self.path.split("?")[0]
            if path == "/api/v1/argus/history":
                if not self._argus_auth():
                    return
                from urllib.parse import parse_qs, urlsplit
                try:
                    after = int(parse_qs(urlsplit(self.path).query).get("after", ["0"])[0])
                    if not 0 <= after <= 1000000000:
                        raise ValueError("invalid history cursor")
                    self._json(200, argus_bridge.history(after))
                except ValueError as exc:
                    self._json(400, {"error": str(exc)})
                except argus_bridge.ArgusUnavailable as exc:
                    self._json(502, {"error": str(exc)})
                return
            if path == "/api/v1/rose/letters":
                if self._argus_auth():
                    self._json(200, rose_post.listing())
                return
            if path == "/api/v1/argus/poems":
                if not self._argus_auth():
                    return
                from urllib.parse import parse_qs, urlsplit
                try:
                    self._json(200, argus_bridge.poems(parse_qs(urlsplit(self.path).query).get("id", [None])[0]))
                except ValueError:
                    self._json(400, {"error": "id must be a number"})
                except argus_bridge.ArgusUnavailable as exc:
                    self._json(502, {"error": str(exc)})
                return
            if path in ("/api/v1/argus/ledgers", "/api/v1/argus/book"):
                if not self._argus_auth():
                    return
                try:
                    self._json(200, argus_bridge.book() if path.endswith("book") else argus_bridge.ledgers())
                except argus_bridge.ArgusUnavailable as exc:
                    self._json(502, {"error": str(exc)})
                return
            if path == "/api/v1/argus/memories":
                if not self._argus_auth():
                    return
                from urllib.parse import parse_qs, urlsplit
                try:
                    query = parse_qs(urlsplit(self.path).query).get("q", [""])[0]
                    if len(query) > 120:
                        raise ValueError("search is too long")
                    self._json(200, argus_bridge.memories(query))
                except ValueError as exc:
                    self._json(400, {"error": str(exc)})
                except argus_bridge.ArgusUnavailable as exc:
                    self._json(502, {"error": str(exc)})
                return
            if path == "/api/v1/argus/records":
                if not self._argus_auth():
                    return
                from urllib.parse import parse_qs, urlsplit
                params = parse_qs(urlsplit(self.path).query)
                try:
                    offset = int(params.get("offset", ["0"])[0])
                    query = params.get("q", [""])[0]
                    if not 0 <= offset <= 1000000 or len(query) > 120:
                        raise ValueError("invalid page or search")
                    self._json(200, argus_bridge.records(offset, query))
                except ValueError as exc:
                    self._json(400, {"error": str(exc)})
                except argus_bridge.ArgusUnavailable as exc:
                    self._json(502, {"error": str(exc)})
                return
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
            noob_page = re.fullmatch(r"/noob/([a-z0-9]{1,32})/?", path)
            if noob_page:
                self._reply(200, read_page("noob.html"), "text/html; charset=utf-8")
                return
            iris_job = re.fullmatch(r"/api/v1/noob/iris/(chat/([0-9a-f]{32})|history)", path)
            if iris_job:
                if not self._argus_auth():
                    return
                try:
                    self._json(200, iris_bridge.job(iris_job.group(2)) if iris_job.group(2) else iris_bridge.history())
                except ValueError as exc:
                    self._json(400, {"error": str(exc)})
                except iris_bridge.IrisUnavailable as exc:
                    self._json(502, {"error": str(exc)})
                return
            noob_api = re.fullmatch(r"/api/v1/noob/([a-z0-9]{1,32})", path)
            if noob_api:
                found = profiles.get(noob_api.group(1)) if profiles else None
                if found is None:
                    self._json(404, {"error": f"no Noob named {noob_api.group(1)!r} in the contact book"})
                else:
                    self._json(200, found)
                return
            if re.fullmatch(r"/projects(/[A-Za-z0-9_.-]{1,64})?/?", path):
                self._reply(200, read_page("projects.html"), "text/html; charset=utf-8")
                return
            project_api = re.fullmatch(r"/api/v1/projects(?:/([A-Za-z0-9_.-]{1,64}))?", path)
            if project_api:
                name = project_api.group(1)
                try:
                    found = work.get(name) if name else work.list()
                except projects.ProjectsUnavailable as exc:
                    self._json(503, {"error": str(exc)})
                    return
                if found is None:
                    self._json(404, {"error": f"no project named {name!r}"})
                else:
                    self._json(200, found)
                return
            if re.fullmatch(r"/composer(/[a-z0-9-]{1,120})?/?", path):
                self._reply(200, read_page("composer.html"), "text/html; charset=utf-8")
                return
            song = re.fullmatch(r"/api/v1/composer(?:/([a-z0-9-]{1,120})(/audio(?:/played|/straight)?)?)?", path)
            if song:
                try:
                    if not song.group(1):
                        self._json(200, {"runs": readings.runs()})
                    elif song.group(2):
                        self._reply(200, readings.audio(song.group(1), song.group(2)[len("/audio/"):]), "audio/ogg")
                    else:
                        self._json(200, readings.whole(song.group(1)))
                except LookupError as exc:
                    self._json(404, {"error": str(exc.args[0])})
                except (OSError, ValueError, RuntimeError) as exc:
                    self._json(500, {"error": str(exc)})
                return
            if path in PAGES:
                if path in ("/argus", "/letters") and not self._argus_auth():
                    return
                self._reply(200, read_page(PAGES[path]), "text/html; charset=utf-8")
                return
            if path in STATIC:
                name, kind = STATIC[path]
                self._reply(200, read_page(name), kind)
                return
            if path == "/api/v1/ollama":
                self._json(200, sampler.current())
                return
            if path.startswith("/api/v1/wall"):
                if board is None:
                    self._json(404, {"error": "the wall is not part of this server"})
                    return
                try:
                    if path == "/api/v1/wall":
                        self._json(200, board.current())
                    elif path == "/api/v1/wall/git":
                        self._json(200, board.git())
                    elif path == "/api/v1/wall/file":
                        q = url_parse.parse_qs(url_parse.urlsplit(self.path).query)
                        self._json(200, board.git_file(q.get("rev", [""])[0], q.get("path", [""])[0]))
                    else:
                        self._json(404, {"error": "not found"})
                except ValueError as exc:
                    self._json(400, {"error": str(exc)})
                return
            if path == "/api/v1/tom":
                self._json(200, {"items": for_tom.read()})
                return
            if path == "/api/v1/presence":
                self._json(200, people.current() if people else {"ready": False})
                return
            if path == "/api/v1/host":
                self._json(200, host.current() if host else {"ready": False})
                return
            if path == "/api/v1/ups":
                now = ups.current() if ups else {"ready": False, "available": False}
                try:
                    now = {**now, "over": nexus_power_watch.summary(1)}       # nexus_power_watch.service
                except (OSError, sqlite3.Error):
                    pass
                self._json(200, now)
                return
            if path == "/api/v1/tokens":
                import urllib.request
                url = os.environ.get("NOOBIA_TOKEN_COUNTER_URL", "http://127.0.0.1:5057")
                try:
                    with urllib.request.urlopen(url.rstrip("/") + "/v1/usage", timeout=1.5) as resp:
                        data = json.load(resp)
                    self._json(200, {"available": True, **(data if isinstance(data, dict) else {})})
                except Exception as exc:
                    self._json(200, {"available": False, "error": type(exc).__name__})
                return
            if path == "/api/v1/nexus":
                self._json(200, {"service": "nexus-web", "aigel": has_aigel, "senses": senses is not None,
                                 "pages": ["/", "/ollama", "/argus", "/projects", "/composer"] + (["/aigel"] if has_aigel else [])
                                          + (["/senses"] if senses is not None else [])})
                return
            if self._dushich("GET", path):
                return
            if self._senses("GET", path):
                return
            if has_aigel:
                super().do_GET()
                return
            self._json(404, {"error": "not found"})

        def do_POST(self):  # noqa: N802
            p = self.path.split("?")[0]
            if p in ("/api/v1/argus/heartbeat", "/api/v1/argus/new"):
                # read the empty "{}" too: left unread, it spoiled the next request on the same connection
                self.rfile.read(max(0, int(self.headers.get("Content-Length") or 0)))
                if not self._argus_auth(write=True):
                    return
                try:
                    self._json(200, argus_bridge.heartbeat() if p.endswith("heartbeat") else argus_bridge.new_conversation())
                except argus_bridge.ArgusUnavailable as exc:
                    self._json(502, {"error": str(exc)})
                return
            if p in ("/api/v1/rose/taken", "/api/v1/rose/letters"):
                body = self.rfile.read(max(0, int(self.headers.get("Content-Length") or 0)))
                if not self._argus_auth(write=True):
                    return
                try:
                    data = json.loads(body)
                    if p.endswith("taken"):
                        rose_post.taken(int(data["id"]), bool(data.get("taken", True)))
                        self._json(200, {"ok": True})
                    else:
                        self._json(200, rose_post.from_rose(str(data["to"]), str(data["text"])))
                        threading.Thread(target=rose_post.deliver, daemon=True).start()
                except (ValueError, KeyError, TypeError) as exc:
                    self._json(400, {"error": str(exc)})
                return
            if p == "/api/v1/tom":
                body = self.rfile.read(max(0, int(self.headers.get("Content-Length") or 0)))
                try:
                    if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
                        raise ValueError("this is sent as application/json")      # so that no foreign page can do it from a browser at home
                    data = json.loads(body)
                    item = for_tom.mark(int(data["id"]), bool(data["done"]), str(data.get("answer") or ""))
                    self._json(200, item)
                    if item["done"]:
                        threading.Thread(target=for_tom.tell, args=(item,), daemon=True).start()
                except LookupError as exc:
                    self._json(404, {"error": str(exc.args[0])})
                except (ValueError, TypeError) as exc:
                    self._json(400, {"error": str(exc)})
                return
            marked = re.fullmatch(r"/api/v1/composer/([a-z0-9-]{1,120})/readings", p)
            if marked:
                body = self.rfile.read(max(0, int(self.headers.get("Content-Length") or 0)))
                try:
                    if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
                        raise ValueError("a reading is sent as application/json")
                    self._json(201, readings.add(marked.group(1), json.loads(body)))
                except LookupError as exc:
                    self._json(404, {"error": str(exc.args[0])})
                except (ValueError, TypeError) as exc:
                    self._json(400, {"error": str(exc)})
                return
            if p == "/api/v1/noob/iris/chat":
                if not self._argus_auth(write=True):
                    return
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if size < 1:
                        raise ValueError("the message is empty")
                    payload = json.loads(self.rfile.read(size))
                    message = payload.get("message") if isinstance(payload, dict) else None
                    if not isinstance(message, str):
                        raise ValueError("message must be text")
                    self._json(202, iris_bridge.send(message))
                except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                    self._json(400, {"error": str(exc)})
                except iris_bridge.IrisUnavailable as exc:
                    self._json(502, {"error": str(exc)})
                return
            if p == "/api/v1/argus/chat":
                if not self._argus_auth(write=True):
                    return
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if size < 1:
                        raise ValueError("the message is empty")
                    payload = json.loads(self.rfile.read(size))
                    message = payload.get("message") if isinstance(payload, dict) else None
                    if not isinstance(message, str) or not message.strip():
                        raise ValueError("the message is empty")
                    self._json(200, argus_bridge.chat(message))
                except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                    self._json(400, {"error": str(exc)})
                except argus_bridge.ArgusUnavailable as exc:
                    self._json(502, {"error": str(exc)})
                return
            if self._dushich("POST", p):
                return
            if self._senses("POST", p):
                return
            if has_aigel:
                super().do_POST()
                return
            self._json(404, {"error": "not found"})

        def do_DELETE(self):  # noqa: N802
            if not self._senses("DELETE", self.path.split("?")[0]):
                self._json(404, {"error": "not found"})

        def do_OPTIONS(self):  # noqa: N802
            # Every page is same-origin now; answer a stray preflight with an empty, sized reply.
            self.send_response(204)
            self.send_header("Allow", "GET, POST, DELETE, OPTIONS")
            self.send_header("Content-Length", "0")
            self.end_headers()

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
    ap = argparse.ArgumentParser(description="nexus-web: Nexus hub, Ollama view, Aigel, and Senses on one port")
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=112)
    ap.add_argument("--no-aigel", action="store_true", help="leave out Aigel's page and intake")
    ap.add_argument("--no-senses", action="store_true", help="leave out the Senses & Tools manager")
    ap.add_argument("--chat-token", default=os.environ.get("AIGEL_CHAT_TOKEN"))
    ap.add_argument("--hosts", default=str(NOOBIA / "aigel/private/intake_hosts.json"))
    ap.add_argument("--state", default=str(NOOBIA / "aigel/private/intake_state.json"))
    ap.add_argument("--view-dir", default=None)
    ap.add_argument("--force-file-log", action="store_true")
    args = ap.parse_args()

    aigel = log = None
    if not args.no_aigel:
        try:
            aigel, log, hosts = build_aigel(args)
        except ValueError as exc:
            print(f"nexus-web: Aigel: {exc}")
            return 2
    senses = None
    if not args.no_senses:
        try:
            senses = load_senses()
        except Exception as exc:  # noqa: BLE001 - the rest of Nexus's pages still serve
            print(f"nexus-web: Senses manager not loaded: {type(exc).__name__}: {exc}", flush=True)
    sampler = ollama_stats.Sampler().start()
    people = presence.PresenceSampler().start()
    host = host_stats.HostSampler(unit_descriptions=lambda: {
        u["unit"]: u["description"] for u in people.current().get("services", [])}).start()
    profiles = noob_profile.Profiles(people)
    ups = ups_stats.UpsSampler().start()
    board = wall.Wall(people, host, sampler, ups=ups).start()
    httpd = ThreadingHTTPServer((args.bind, args.port),
                                make_handler(sampler, aigel, people, host, senses, profiles, board, ups=ups))
    httpd.daemon_threads = True
    if log is not None:
        log.write(f"aigel intake listening on {args.bind}:{args.port} (nexus-web) hosts={sorted(hosts)}")
    print(f"nexus-web: listening on http://{args.bind}:{args.port} "
          f"(aigel {'on' if aigel else 'off'}, senses {'on' if senses else 'off'})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for s in (sampler, people, host, ups, board):
            s.stop()
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
