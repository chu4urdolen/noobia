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
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(NOOBIA / "common/tools"))
import contact_book  # noqa: E402
import argus_bridge  # noqa: E402
import host_stats  # noqa: E402
import nexus_web  # noqa: E402
import noob_profile  # noqa: E402
import ollama_stats  # noqa: E402
import presence  # noqa: E402


class ParserTest(unittest.TestCase):
    def test_syra_needs_a_recent_machine_check(self):
        with tempfile.TemporaryDirectory() as d, patch.object(presence.time, "time", return_value=200):
            state = Path(d) / "presence.json"
            for when, online in ((199, True), (199, None), (70, True)):
                state.write_text(json.dumps({"machines": {"syra": {"checked_at": when, "online": online}}}))
                result = presence.forge_state("Syra", state)
                if online and when == 199:
                    self.assertEqual(result["where"], "Syra")
                else:
                    self.assertIsNone(result)

    def test_argus_chat_queues_own_voice_on_nexus_when_enabled(self):
        with patch.object(argus_bridge, "argus_voice_enabled", return_value=True), \
             patch.object(argus_bridge, "call", return_value={"reply": "I keep the record."}) as call, \
             patch.object(argus_bridge._speech, "submit") as submit:
            self.assertEqual(argus_bridge.chat("What happened?"), {"reply": "I keep the record."})
        call.assert_called_once()
        submit.assert_called_once_with(argus_bridge._speak_reply, "I keep the record.")

    def test_a_book_not_yet_on_his_pi_says_so(self):
        for error in ("argus_web_records.py: error: unrecognized arguments: --book", "can't open file: [Errno 2] No such file or directory"):
            with patch.object(argus_bridge, "call", side_effect=argus_bridge.ArgusUnavailable(error)):
                self.assertIn("not on Argus's Pi yet", argus_bridge.book()["waiting"])
                self.assertIn("not on Argus's Pi yet", argus_bridge.poems()["waiting"])
        with patch.object(argus_bridge, "call", side_effect=argus_bridge.ArgusUnavailable("timed out")):
            self.assertRaises(argus_bridge.ArgusUnavailable, argus_bridge.book)
        self.assertRaises(ValueError, argus_bridge.poems, "1; ls")

    def test_argus_chat_silent_when_voice_disabled(self):
        with patch.object(argus_bridge, "argus_voice_enabled", return_value=False), \
             patch.object(argus_bridge, "call", return_value={"reply": "I keep the record."}), \
             patch.object(argus_bridge._speech, "submit") as submit:
            self.assertEqual(argus_bridge.chat("What happened?"), {"reply": "I keep the record."})
        submit.assert_not_called()

    def test_argus_ssh_arguments_are_shell_quoted(self):
        with patch.object(argus_bridge.subprocess, "run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = b'{"items":[]}'
            argus_bridge.records(0, "Rose; touch /tmp/unsafe")
            command = run.call_args.args[0][-1]
            self.assertIn("--query 'Rose; touch /tmp/unsafe'", command)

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


class HostStatsTest(unittest.TestCase):
    def test_backup_state_follows_the_age_of_the_last_good_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            self.assertEqual(host_stats.backup(path), {"state": "none"})
            path.write_text(json.dumps({"time": 1000, "files": 5, "size_mb": 2, "databases": 1, "problems": ["x"]}))
            for hours, state in ((1, "fresh"), (31, "late"), (73, "old")):
                self.assertEqual(host_stats.backup(path, 1000 + hours * 3600)["state"], state)
            self.assertEqual(host_stats.backup(path, 1000)["problems"], 1)
            path.write_text("half a fi")
            self.assertEqual(host_stats.backup(path), {"state": "none"})

    def test_vitals_parsers(self):
        self.assertEqual(host_stats.cpu_times("cpu  100 0 50 800 50 0 0 0 0 0\ncpu0 1 2 3 4"), (150, 1000))
        mem = host_stats.meminfo("MemTotal: 2097152 kB\nMemAvailable: 1048576 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB")
        self.assertEqual((mem["mem_used_gib"], mem["mem_total_gib"]), (1.0, 2.0))
        dev = "Inter-|\n face |bytes\n  wlan0: 1000 5 0 0 0 0 0 0 2000 6 0 0 0 0 0 0\n"
        self.assertEqual(host_stats.net_bytes(dev, "wlan0"), (1000, 2000))
        self.assertIsNone(host_stats.net_bytes(dev, "eth9"))
        stats = " 259 0 nvme0n1 10 0 400 0 20 0 800 0 0 0 0\n 259 1 nvme0n1p1 1 0 9 0 1 0 9 0 0 0 0\n"
        self.assertEqual(host_stats.disk_sectors(stats), (400, 800))

    def test_socket_addresses(self):
        self.assertEqual(host_stats._hex_addr("0100007F:0070"), "127.0.0.1:112")
        self.assertEqual(host_stats._hex_addr("00000000000000000000000000000000:0016"), ":::22")
        self.assertEqual(host_stats._hex_addr("00000000000000000000000001000000:0277"), "::1:631")

    @unittest.skipIf(os.environ.get("NOOBIA_TEST_SANDBOX"), "live test: needs Nexus's real ports")
    def test_live_ports_include_ssh(self):
        self.assertIn(22, {p["port"] for p in host_stats.ports({})["ports"]})

    def test_last_reading_per_boot(self):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder) / "reset.jsonl"
            log.write_text("\n".join(json.dumps(r) for r in (
                {"time": 1, "boot_id": "aaaaaaaa-0000-0000-0000-000000000001", "cpu_mC": 70000, "gpu": ["60", "300.5", "80"]},
                {"time": 2, "boot_id": "aaaaaaaa-0000-0000-0000-000000000001", "cpu_mC": 77000, "gpu": ["68", "399.9", "91"]},
                {"time": 3, "boot_id": "bbbbbbbb-0000-0000-0000-000000000002", "cpu_mC": 50000, "gpu": []})) + "\n")
            found = host_stats.last_readings(log, {"aaaaaaaa000000000000000000000001"})
        self.assertEqual(list(found), ["aaaaaaaa000000000000000000000001"])
        r = found["aaaaaaaa000000000000000000000001"]
        self.assertEqual((r["time"], r["cpu_c"], r["gpu_w"], r["gpu_util"]), (2, 77.0, 399.9, 91.0))


class NoobProfileTest(unittest.TestCase):
    def test_iris_page_lists_reader_channels_and_manual_inputs(self):
        profile = noob_profile.tools_and_senses("iris")
        self.assertEqual([s["name"] for s in profile["senses"]],
                         ["Light", "Temperature", "Humidity", "Distance", "Sound level",
                          "ESP link health", "Camera", "IR receiver"])
        self.assertIn("Three scheduled Neo readers", profile["senses_note"])
        self.assertEqual(profile["senses"][-2]["cadence"], "On demand")
        self.assertEqual(profile["senses"][-1]["cadence"], "Manual fixture")

    def test_slugs(self):
        self.assertEqual([noob_profile.slug(n) for n in ("Gwyn App Nub", "Lynx", "Aigel")], ["gwyn", "lynx", "aigel"])

    def test_shape(self):
        raw = {"where": "x:/m/", "journal_count": 2, "journal_last_day": "2026-12-03",
               "journal": "private text must never reach the page",
               "notes": [{"id": "n1", "ts": 5.0, "text": "t", "tags": "a", "processed": 1}],
               "notes_total": 3, "notes_processed": 1,
               "life_story": {"life_so_far": "L", "yesterday": "Y", "last_checkpoint_day": "2026-12-01"}}
        shaped = noob_profile.shape(raw)
        self.assertEqual(shaped["notes"]["total"], 3)
        self.assertTrue(shaped["notes"]["latest"][0]["processed"])
        self.assertEqual(shaped["life_story"]["checkpoint"], "2026-12-01")
        self.assertEqual(shaped["journal"], {"present": True, "count": 2, "last_day": "2026-12-03"})
        self.assertNotIn("private text", str(shaped))
        bare = noob_profile.shape({"journal": None})
        self.assertEqual((bare["notes"], bare["life_story"], bare["journal"]["present"]), (None, None, False))

    def test_offline_and_human_noobs_are_not_read(self):
        profiles = noob_profile.Profiles()
        person = {"name": "Rose", "machine": None, "ip": "192.168.100.108"}
        off = profiles.continuity("rose", person, {"state": "offline"})
        self.assertFalse(off["available"])
        self.assertIn("only while they are online", off["reason"])
        self.assertFalse(profiles.continuity("noob", {"name": "Noob", "machine": None, "ip": None},
                                             {"state": "human"})["available"])

    def test_local_noob_reads_its_journal(self):
        found = noob_profile.Profiles().continuity(
            "gwyn", {"name": "Gwyn App Nub", "machine": "Nexus", "ip": "x"}, {"state": "online"})
        self.assertTrue(found["available"])
        self.assertTrue(found["journal"]["present"])


class FakeProfiles:
    def get(self, noob):
        return {"slug": noob, "name": "Lynx"} if noob == "lynx" else None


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
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), nexus_web.make_handler(
            FakeSampler(), aigel, FakeSampler(), FakeSampler(), nexus_web.load_senses(), FakeProfiles()))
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
        for path, marker in (("/", b"<title>Nexus</title>"), ("/ollama", b"Ollama"),
                             ("/aigel", b"Aigel"), ("/argus", b"Historian records")):
            code, kind, body = self.get(path)
            self.assertEqual((code, kind.split(";")[0]), (200, "text/html"), path)
            self.assertIn(marker, body, path)

    def test_noob_pages(self):
        code, kind, body = self.get("/noob/lynx")
        self.assertEqual((code, kind.split(";")[0]), (200, "text/html"))
        self.assertIn(b"/api/v1/noob/", body)
        self.assertEqual(json.loads(self.get("/api/v1/noob/lynx")[2])["name"], "Lynx")
        self.assertEqual(self.get("/api/v1/noob/nobody")[0], 404)
        self.assertEqual(self.get("/noob/..%2Fetc")[0], 404)

    def test_static_files(self):
        self.assertEqual(self.get("/static/nexus.css")[1].split(";")[0], "text/css")
        self.assertIn(b"NexusChart", self.get("/static/charts.js")[2])
        self.assertEqual(self.get("/static/../nexus_web.py")[0], 404)

    def test_senses_manager_is_mounted(self):
        code, kind, body = self.get("/senses")
        self.assertEqual((code, kind.split(";")[0]), (200, "text/html"))
        self.assertIn(b"/api/noobs", body)
        code, _, body = self.get("/api/noobs")
        self.assertEqual(code, 200)
        self.assertIsInstance(json.loads(body), (list, dict))
        request = urllib.request.Request(self.base + "/api/noobs", method="OPTIONS")
        with urllib.request.urlopen(request, timeout=5) as reply:
            self.assertEqual((reply.status, reply.headers["Content-Length"]), (204, "0"))

    def test_data_endpoints(self):
        self.assertTrue(json.loads(self.get("/api/v1/host")[2])["fake"])
        nexus = json.loads(self.get("/api/v1/nexus")[2])
        self.assertEqual(nexus["pages"], ["/", "/ollama", "/argus", "/projects", "/composer", "/aigel", "/senses"])
        self.assertTrue(json.loads(self.get("/api/v1/ollama")[2])["fake"])
        self.assertTrue(json.loads(self.get("/api/v1/presence")[2])["fake"])
        self.assertTrue(json.loads(self.get("/api/v1/nexus")[2])["aigel"])

    def test_argus_requires_local_key_tunnel_and_serves_records_and_chat(self):
        remote_host = {"Host": "192.168.100.106:112"}
        request = urllib.request.Request(self.base + "/argus", headers=remote_host)
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(error.exception.code, 403)
        for path, data in (("/api/v1/argus/records", None), ("/api/v1/argus/history", None),
                           ("/api/v1/argus/chat", b'{}'),
                           ("/api/v1/argus/memories", None), ("/api/v1/argus/new", b'{}'),
                           ("/api/v1/argus/heartbeat", b'{}')):
            request = urllib.request.Request(self.base + path, data=data, headers=remote_host)
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(error.exception.code, 403)
        with patch.object(nexus_web.argus_bridge, "heartbeat", return_value={"open": True}) as heartbeat:
            request = urllib.request.Request(self.base + "/api/v1/argus/heartbeat", data=b'{}',
                                             headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=5) as reply:
                self.assertTrue(json.load(reply)["open"])
            heartbeat.assert_called_once_with()
        with patch.object(nexus_web.argus_bridge, "new_conversation", return_value={"closed": True}) as new:
            request = urllib.request.Request(self.base + "/api/v1/argus/new", data=b'{}',
                                             headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=5) as reply:
                self.assertTrue(json.load(reply)["closed"])
            new.assert_called_once_with()
        with patch.object(nexus_web.argus_bridge, "heartbeat", return_value={"open": True}), \
                patch.object(nexus_web.argus_bridge, "poems", return_value={"poems": []}):
            import http.client                      # one reused connection, as a browser does it
            line = http.client.HTTPConnection(self.base.removeprefix("http://"), timeout=5)
            for method, path, body in (("POST", "heartbeat", "{}"), ("GET", "poems", None)):
                line.request(method, "/api/v1/argus/" + path, body=body, headers={"Content-Type": "application/json"})
                reply = line.getresponse()
                self.assertEqual((reply.status, reply.read()[:1]), (200, b"{"))
            line.close()
        with patch.object(nexus_web.argus_bridge, "memories", return_value={"items": []}) as memories:
            with urllib.request.urlopen(self.base + "/api/v1/argus/memories?q=Lynx%20rest", timeout=5) as reply:
                self.assertEqual(json.load(reply)["items"], [])
            memories.assert_called_once_with("Lynx rest")
        with patch.object(nexus_web.argus_bridge, "history", return_value={"items": [], "next_after": 7}) as history:
            request = urllib.request.Request(self.base + "/api/v1/argus/history?after=7")
            with urllib.request.urlopen(request, timeout=5) as reply:
                self.assertEqual(json.load(reply)["next_after"], 7)
            history.assert_called_once_with(7)
        with patch.object(nexus_web.argus_bridge, "records", return_value={"items": [], "next_offset": None}) as records:
            request = urllib.request.Request(self.base + "/api/v1/argus/records?offset=2&q=rose")
            with urllib.request.urlopen(request, timeout=5) as reply:
                self.assertEqual(json.load(reply)["items"], [])
            records.assert_called_once_with(2, "rose")
        with patch.object(nexus_web.argus_bridge, "chat", return_value={"reply": "I remember."}) as chat:
            request = urllib.request.Request(self.base + "/api/v1/argus/chat",
                                             data=b'{"message":"Hello"}',
                                             headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=5) as reply:
                self.assertEqual(json.load(reply)["reply"], "I remember.")
            chat.assert_called_once_with("Hello")
            request = urllib.request.Request(self.base + "/api/v1/argus/chat",
                                             data=b'{"message":"Hello"}',
                                             headers={"Content-Type": "application/json", "Origin": "http://attacker.invalid"})
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request, timeout=5)
            self.assertEqual(error.exception.code, 403)

    def test_aigel_api_is_unchanged(self):
        code, _, body = self.get("/api/v1/status")
        self.assertEqual(code, 200)
        self.assertIn("hosts", json.loads(body))
        code, _, body = self.get("/api/v1/chunk", data=b"{}")
        self.assertEqual((code, json.loads(body)), (400, {"error": "missing host"}))
        self.assertEqual(self.get("/nowhere")[0], 404)


if __name__ == "__main__":
    unittest.main()
