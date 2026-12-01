"""Tests for nexus-web: parsers offline, then the real server on a spare port."""

import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(NOOBIA / "common/tools"))
import contact_book  # noqa: E402
import nexus_web  # noqa: E402
import ollama_stats  # noqa: E402
import presence  # noqa: E402


class ParserTest(unittest.TestCase):
    def test_go_durations(self):
        self.assertEqual(ollama_stats.go_duration("1m0s"), 60.0)
        self.assertAlmostEqual(ollama_stats.go_duration("13.89s"), 13.89)
        self.assertAlmostEqual(ollama_stats.go_duration("40.85ms"), 0.04085)
        self.assertAlmostEqual(ollama_stats.go_duration("33.413µs"), 33.413e-6)
        self.assertEqual(ollama_stats.go_duration("1h2m3s"), 3723.0)
        self.assertIsNone(ollama_stats.go_duration("soon"))

    def test_gin_lines_keep_generation_only(self):
        lines = [
            'time=x [GIN] 2026/12/02 - 00:32:00 | 200 |     1m0s |       127.0.0.1 | POST     "/v1/responses"',
            '[GIN] 2026/12/02 - 00:32:01 | 200 |   2.51ms |       127.0.0.1 | GET      "/api/version"',
            '[GIN] 2026/12/02 - 00:32:02 | 500 |    9.42s |       127.0.0.1 | POST     "/api/chat"',
            "unrelated line",
        ]
        found = ollama_stats.parse_gin(lines)
        self.assertEqual([(r["endpoint"], r["seconds"], r["status"]) for r in found],
                         [("/v1/responses", 60.0, 200), ("/api/chat", 9.42, 500)])
        summary = ollama_stats.summarize_requests(found)
        self.assertEqual((summary["count"], summary["errors"], summary["max_s"]), (2, 1, 60.0))
        self.assertEqual(summary["last"][0]["endpoint"], "/api/chat")

    def test_gpu_line(self):
        gpu = ollama_stats.parse_gpu("100, 28567, 32607, 399.84, 400.00, 69, 51, 2010, NVIDIA GeForce RTX 5090")
        self.assertEqual((gpu["util_pct"], gpu["power_w"], gpu["name"]), (100.0, 399.84, "NVIDIA GeForce RTX 5090"))
        self.assertIsNone(ollama_stats.parse_gpu("1, 2"))
        self.assertIsNone(ollama_stats.parse_gpu("[N/A], 1, 2, 3, 4, 5, [N/A], 7, X")["util_pct"])

    def test_systemctl_show_blocks(self):
        text = "Id=a.service\nActiveState=active\n\nId=b.service\nActiveState=failed\n"
        self.assertEqual([u["Id"] for u in presence.parse_show(text)], ["a.service", "b.service"])


class ContactBookTest(unittest.TestCase):
    BOOK = """# book
| Inhabitant | Who and where | Current contact route | Agent instructions | Address | Probe ports |
| --- | --- | --- | --- | --- | --- |
| Aria | `aria` on Nexus | Codex | `/noobia/aria/AGENTS.md` | Nexus | — |
| Lynx | phone | NRP/1 | — | 192.168.100.107 | 2222, 4243 |
| Iris | camera | tools | — | — | — |

## Machines

| Machine | Address | Probe ports | What it is |
| --- | --- | --- | --- |
| Nexus | 192.168.100.106 | 22, 112 | workshop |
"""

    def test_addresses_resolve_through_machines(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "CONTACT-BOOK.md"
            path.write_text(self.BOOK, encoding="utf-8")
            book = contact_book.read(path)
        people = {p["name"]: p for p in book["inhabitants"]}
        self.assertEqual((people["Aria"]["ip"], people["Aria"]["machine"]), ("192.168.100.106", "Nexus"))
        self.assertEqual(people["Aria"]["instructions"], "/noobia/aria/AGENTS.md")
        self.assertEqual((people["Lynx"]["ip"], people["Lynx"]["ports"]), ("192.168.100.107", [2222, 4243]))
        self.assertEqual((people["Iris"]["ip"], people["Iris"]["address"]), (None, ""))
        self.assertEqual(book["machines"][0]["ports"], [22, 112])

    def test_the_real_contact_book_reads(self):
        book = contact_book.read()
        names = {p["name"] for p in book["inhabitants"]}
        self.assertTrue({"Aria", "Lynx", "Gwyn App Nub", "Aigel"} <= names)
        self.assertIn("Nexus", {m["name"] for m in book["machines"]})


class FakeSampler:
    def current(self):
        return {"ready": True, "line": [], "fake": True}


class ServerTest(unittest.TestCase):
    """The real handler on a spare port, with Aigel built from throwaway state."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        root = Path(cls.folder.name)
        (root / "hosts.json").write_text("{}")
        args = type("Args", (), dict(hosts=str(root / "hosts.json"), state=str(root / "state.json"),
                                     view_dir=str(root), force_file_log=True, chat_token="t"))
        aigel, _, _ = nexus_web.build_aigel(args)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0),
                                        nexus_web.make_handler(FakeSampler(), aigel, FakeSampler()))
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.folder.cleanup()

    def get(self, path, data=None):
        try:
            with urllib.request.urlopen(self.base + path, data=data, timeout=5) as reply:
                return reply.status, reply.headers.get("Content-Type", ""), reply.read()
        except urllib.error.HTTPError as err:
            return err.code, err.headers.get("Content-Type", ""), err.read()

    def test_pages(self):
        for path, marker in (("/", b"<title>Nexus</title>"), ("/ollama", b"Ollama"), ("/aigel", b"Aigel")):
            code, kind, body = self.get(path)
            self.assertEqual((code, kind.split(";")[0]), (200, "text/html"), path)
            self.assertIn(marker, body, path)

    def test_data_endpoints(self):
        self.assertTrue(json.loads(self.get("/api/v1/ollama")[2])["fake"])
        self.assertTrue(json.loads(self.get("/api/v1/presence")[2])["fake"])
        self.assertTrue(json.loads(self.get("/api/v1/nexus")[2])["aigel"])

    def test_aigel_api_is_unchanged(self):
        code, _, body = self.get("/api/v1/status")
        self.assertEqual(code, 200)
        self.assertIn("hosts", json.loads(body))
        code, _, body = self.get("/api/v1/chunk", data=b"{}")
        self.assertEqual((code, json.loads(body)), (400, {"error": "missing host"}))
        self.assertEqual(self.get("/nowhere")[0], 404)


if __name__ == "__main__":
    unittest.main()
