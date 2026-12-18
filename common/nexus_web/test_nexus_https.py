"""TLS and certificate boundary for the public Nexus page."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import ssl
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

import nexus_https
import provision_certs


class Backend(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):  # noqa: N802
        data = b"backend"
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length", "0")))
        data = self.headers.get("X-Noobia-Signature", "missing").encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        return None


class HTTPSBoundaryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.certs = Path(cls.temp.name) / "argus/private/web_tls"
        old = provision_certs.ROOT
        try:
            provision_certs.ROOT = cls.certs
            provision_certs.main()
        finally:
            provision_certs.ROOT = old
        cls.backend = ThreadingHTTPServer(("127.0.0.1", 0), Backend)
        threading.Thread(target=cls.backend.serve_forever, daemon=True).start()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cls.certs / "server.crt", cls.certs / "server.key")
        context.load_verify_locations(cafile=cls.certs / "ca.crt")
        context.verify_mode = ssl.CERT_OPTIONAL
        cls.gateway = nexus_https.MixedHTTPServer(("127.0.0.1", 0), nexus_https.Handler, context)
        cls.gateway.backend_port = cls.backend.server_address[1]
        cls.base = f"https://127.0.0.1:{cls.gateway.server_address[1]}"
        threading.Thread(target=cls.gateway.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        for server in (cls.gateway, cls.backend):
            server.shutdown()
            server.server_close()
        cls.temp.cleanup()

    def opener(self, client=False):
        context = ssl.create_default_context(cafile=self.certs / "ca.crt")
        if client:
            context.load_cert_chain(self.certs / "nexus-firefox.crt", self.certs / "nexus-firefox.key")
        return build_opener(HTTPSHandler(context=context), NoRedirect())

    def test_https_hub_and_argus_certificate(self):
        with self.opener().open(self.base + "/", timeout=3) as reply:
            self.assertEqual(reply.read(), b"backend")
        with self.assertRaises(HTTPError) as error:
            self.opener().open(self.base + "/argus", timeout=3)
        self.assertEqual(error.exception.code, 403)
        with self.opener(client=True).open(self.base + "/argus", timeout=3) as reply:
            self.assertEqual(reply.read(), b"backend")
        with self.opener(client=True).open(self.base + "/api/v1/argus/records", timeout=3) as reply:
            self.assertEqual(reply.read(), b"backend")
        request = Request(self.base + "/api/v1/argus/chat", data=b'{}',
                          headers={"Content-Type": "application/json", "Origin": "https://other.invalid"})
        with self.assertRaises(HTTPError) as denied:
            self.opener(client=True).open(request, timeout=3)
        self.assertEqual(denied.exception.code, 403)

    def test_letters_with_rose_all_the_way_through(self):
        import json
        from unittest import mock
        import nexus_web
        post = nexus_web.rose_post
        real = ThreadingHTTPServer(("127.0.0.1", 0), nexus_web.make_handler(mock.Mock()))
        threading.Thread(target=real.serve_forever, daemon=True).start()
        self.addCleanup(real.server_close)
        self.addCleanup(real.shutdown)
        got = []
        with mock.patch.object(self.gateway, "backend_port", real.server_address[1]), \
                mock.patch.object(post, "DB", Path(self.temp.name) / "letters.db"), \
                mock.patch.object(post, "send", side_effect=lambda name, text: got.append(name)):
            number = post.to_rose("Argus", "Dear Rose")["id"]

            def ask(path, body=None, client=True):
                request = Request(self.base + path, data=None if body is None else json.dumps(body).encode(),
                                  headers={"Content-Type": "application/json", "Origin": self.base})
                with self.opener(client=client).open(request, timeout=5) as reply:
                    return reply.read()
            for path in ("/letters", "/api/v1/rose/letters"):
                with self.assertRaises(HTTPError) as denied:
                    ask(path, client=False)
                self.assertEqual(denied.exception.code, 403)
            self.assertIn(b"Waiting for Rose", ask("/letters"))
            self.assertEqual(json.loads(ask("/api/v1/rose/letters"))["waiting"][0]["body"], "Dear Rose")
            ask("/api/v1/rose/taken", {"id": number})
            self.assertTrue(json.loads(ask("/api/v1/rose/letters", {"to": "Argus", "text": "Dear Argus \U0001f339"}))["ok"])
            for _ in range(50):
                if got:
                    break
                threading.Event().wait(0.05)
            left = json.loads(ask("/api/v1/rose/letters"))
        self.assertEqual((got, left["waiting"], left["done"][0]["body"]), (["Argus"], [], "Dear Argus \U0001f339"))

    def test_http_browser_redirect_and_argus_api_denial(self):
        base = self.base.replace("https:", "http:")
        with self.assertRaises(HTTPError) as redirect:
            self.opener().open(base + "/argus", timeout=3)
        self.assertEqual(redirect.exception.code, 308)
        self.assertEqual(redirect.exception.headers["Location"], "https://127.0.0.1:112/argus")
        with self.assertRaises(HTTPError) as denied:
            self.opener().open(base + "/api/v1/argus/records", timeout=3)
        self.assertEqual(denied.exception.code, 403)
        with self.opener().open(base + "/api/v1/status", timeout=3) as legacy:
            self.assertEqual(legacy.read(), b"backend")
        request = Request(base + "/api/v1/chunk", data=b'{}', headers={"X-Noobia-Signature": "test-signature"})
        with self.opener().open(request, timeout=3) as legacy:
            self.assertEqual(legacy.read(), b"test-signature")


if __name__ == "__main__":
    unittest.main()
