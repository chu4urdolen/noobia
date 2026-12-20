#!/usr/bin/env python3
import json
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.request

from common.services.token_counter import TokenCounterStore, make_handler


class TokenCounterTest(unittest.TestCase):
    def test_day_hour_minute_caps_and_resets(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / "usage.json"
            store = TokenCounterStore(state)
            t0 = 1766188800.0  # 2025-12-20T00:00:00Z
            store.record("openrouter", total_tokens=100, noob="lynx", model="openrouter/free", now=t0)
            store.record("openrouter", total_tokens=150, noob="iris", model="openrouter/free", now=t0 + 10)
            self.assertEqual(state.stat().st_mode & 0o777, 0o600)
            # Minute cap hit at 2
            res = store.check("openrouter", minute_request_limit=2, now=t0 + 20)
            self.assertFalse(res["allowed"])
            self.assertEqual(res["reason"], "minute_request_limit")
            # Next minute resets minute_calls, keeps hour and day
            res2 = store.check("openrouter", minute_request_limit=2, hourly_request_limit=2, now=t0 + 65)
            self.assertFalse(res2["allowed"])
            self.assertEqual(res2["reason"], "hourly_request_limit")
            # Next hour resets hour_calls, keeps day
            res3 = store.check("openrouter", hourly_request_limit=2, daily_request_limit=2, now=t0 + 3605)
            self.assertFalse(res3["allowed"])
            self.assertEqual(res3["reason"], "daily_request_limit")
            # Next UTC day resets everything, while preserving yesterday in 30-day history
            res4 = store.check("openrouter", daily_request_limit=2, now=t0 + 86405)
            self.assertTrue(res4["allowed"])
            snap = store.snapshot(now=t0 + 86405, days=30)
            self.assertEqual(len(snap["history_30d"]), 30)
            self.assertEqual(snap["history_30d"][-2]["tokens"], 250)
            self.assertEqual(snap["history_30d"][-2]["by_provider"]["openrouter"]["calls"], 2)
            self.assertEqual(snap["history_30d"][-1]["tokens"], 0)

    def test_http_endpoints_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            store = TokenCounterStore(Path(d) / "usage.json")
            srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store))
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                base = f"http://127.0.0.1:{port}"
                with urllib.request.urlopen(base + "/health", timeout=5) as r:
                    self.assertTrue(json.load(r)["ok"])
                rec = urllib.request.Request(
                    base + "/v1/record",
                    data=json.dumps({"provider": "groq", "noob": "lynx", "total_tokens": 500}).encode(),
                    headers={"Content-Type": "application/json"}, method="POST",
                )
                with urllib.request.urlopen(rec, timeout=5) as r:
                    self.assertTrue(json.load(r)["ok"])
                chk = urllib.request.Request(
                    base + "/v1/check",
                    data=json.dumps({"provider": "groq", "daily_token_limit": 500}).encode(),
                    headers={"Content-Type": "application/json"}, method="POST",
                )
                with urllib.request.urlopen(chk, timeout=5) as r:
                    d2 = json.load(r)
                    self.assertFalse(d2["allowed"])
                    self.assertEqual(d2["reason"], "daily_token_limit")
                with urllib.request.urlopen(base + "/v1/usage", timeout=5) as r:
                    snap = json.load(r)
                    self.assertEqual(snap["by_noob"]["lynx"]["tokens"], 500)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
