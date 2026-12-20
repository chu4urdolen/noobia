#!/usr/bin/env python3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.request

from common.autonomy.cloud_fallback_proxy import FallbackRouter, make_handler
from common.services.token_counter import TokenCounterStore, make_handler as make_counter_handler


class CloudFallbackProxyTest(unittest.TestCase):
    def test_cloud_failover_and_shared_token_counter(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            # 1. Mock shared Nexus token counter
            store = TokenCounterStore(root / "counter.json")
            csrv = ThreadingHTTPServer(("127.0.0.1", 0), make_counter_handler(store))
            cport = csrv.server_address[1]
            threading.Thread(target=csrv.serve_forever, daemon=True).start()

            # 2. Mock failing provider (413) + succeeding provider (200)
            class MockUpstream(BaseHTTPRequestHandler):
                def log_message(self, *a):
                    return
                def do_POST(self):
                    n = int(self.headers.get("Content-Length", "0"))
                    body = json.loads(self.rfile.read(n))
                    if body.get("model") == "qwen/qwen3.8-27b":
                        self.send_response(413)
                        self.end_headers()
                        self.wfile.write(b'{"error":"too large"}')
                        return
                    out = json.dumps({
                        "status": "completed",
                        "model": body["model"],
                        "output": [{"type": "message", "content": [{"type": "output_text", "text": "OK"}]}],
                        "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120},
                    }).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(out)))
                    self.end_headers()
                    self.wfile.write(out)

            usrv = ThreadingHTTPServer(("127.0.0.1", 0), MockUpstream)
            uport = usrv.server_address[1]
            threading.Thread(target=usrv.serve_forever, daemon=True).start()

            k1 = root / "k1.key"
            k2 = root / "k2.key"
            k1.write_text("key1\n")
            k2.write_text("key2\n")

            router = FallbackRouter({
                "name": "argus",
                "allow_cloud_fallback": True,
                "nexus": {"base_url": "http://127.0.0.1:1/v1"},  # unreachable
                "token_counter_url": f"http://127.0.0.1:{cport}",
                "cloud_usage_file": str(root / "local_usage.json"),
                "audit_file": str(root / "audit.jsonl"),
                "cloud_brain": [
                    {"name": "groq", "base_url": f"http://127.0.0.1:{uport}/v1", "model": "qwen/qwen3.8-27b", "key_path": str(k1)},
                    {"name": "openai", "base_url": f"http://127.0.0.1:{uport}/v1", "model": "gpt-5.4-mini", "key_path": str(k2)},
                ],
            })
            psrv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(router))
            pport = psrv.server_address[1]
            threading.Thread(target=psrv.serve_forever, daemon=True).start()

            try:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{pport}/v1/responses",
                    data=json.dumps({"model": "qwen3.8-27b", "input": "hi"}).encode(),
                    headers={"Content-Type": "application/json"}, method="POST",
                )
                with urllib.request.urlopen(req, timeout=10) as r:
                    data = json.load(r)
                self.assertEqual(data["model"], "gpt-5.4-mini")
                snap = store.snapshot()
                self.assertEqual(snap["by_noob"]["argus"]["tokens"], 120)
                self.assertEqual(snap["by_provider"]["openai"]["calls"], 1)
            finally:
                psrv.shutdown(); psrv.server_close()
                usrv.shutdown(); usrv.server_close()
                csrv.shutdown(); csrv.server_close()


if __name__ == "__main__":
    unittest.main()
