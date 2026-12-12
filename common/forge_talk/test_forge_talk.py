"""Offline tests for forge talk: no tmux, SSH, or Noob is touched."""

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
TMP = tempfile.mkdtemp(prefix="forge-talk-test-")
os.environ["FORGE_TALK_STATE"] = TMP
import forge_talk as ft  # noqa: E402
import presence_service as ps  # noqa: E402
import live_contacts as lc  # noqa: E402
import council  # noqa: E402
import sqlite3  # noqa: E402

E = "\x1b"
CODEX_EMPTY = f"history\n\n{E}[1m›{E}[0m {E}[2mAsk Codex to do anything{E}[0m\n\n  {E}[38;5;223mqwen{E}[39m\n"
CODEX_DRAFT = f"› old message in history\n{E}[1m›{E}[0m Aria, please make it simple\n  status\n"
CLAUDE_EMPTY = f"{E}[38;5;244m───{E}[39m\n{E}[38;5;246m❯\xa0{E}[39m\n{E}[38;5;244m──{E}[39m\n  bypass\n"
CLAUDE_DRAFT = f"──\n{E}[38;5;246m❯\xa0{E}[39mShe replie\n──\n"
AGY_EMPTY = f"> Gwyn: hi\n───\n{E}[94m>{E}[39m\n───\n? for shortcuts\n"
AGY_DRAFT = f"───\n{E}[94m>{E}[39m half a thought\n───\n"
DIALOG = "Do you want to proceed?\n  1. Yes\n  2. No\n"


class InputLine(unittest.TestCase):
    def test_empty_boxes(self):
        for screen in (CODEX_EMPTY, CLAUDE_EMPTY, AGY_EMPTY):
            self.assertEqual(ft.input_line(screen), "")

    def test_drafts(self):
        self.assertEqual(ft.input_line(CODEX_DRAFT), "Aria, please make it simple")
        self.assertEqual(ft.input_line(CLAUDE_DRAFT), "She replie")
        self.assertEqual(ft.input_line(AGY_DRAFT), "half a thought")

    def test_no_box(self):
        self.assertIsNone(ft.input_line(DIALOG))


class Interpret(unittest.TestCase):
    def test_codex_newest_lock_wins_over_startup_thread(self):
        snap = {"panes": [{"session": "noobia-aria-x", "pane": "%2", "pid": 1, "files": {
            "/h/.codex/thread-writer-locks/01a23af1-9f49-77f1-9743-19427b04241c.lock": 100.0,
            "/h/.codex/thread-writer-locks/01a218a4-b55d-76b0-b6eb-25e94b720cb6.lock": 200.0,
            "/h/.codex/sessions/rollout-2026-01a218a4-b55d-76b0-b6eb-25e94b720cb6.jsonl": 300.0}}]}
        found = ft.interpret(ft.NOOBS["aria"], snap, content=lambda *a: True)
        self.assertEqual(found["conversation_id"], "01a218a4-b55d-76b0-b6eb-25e94b720cb6")
        self.assertEqual(found["pane"], "%2")

    def test_claude_session_file(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "sessions/42.json"
            f.parent.mkdir()
            f.write_text(json.dumps({"sessionId": "6045fd02-b41a-45a0-9a18-edc733d3da84", "status": "idle",
                                     "updatedAt": 1}))
            snap = {"panes": [{"session": "noobia-gwyn-1", "pane": "%1", "pid": 42, "files": {str(f): 1.0}}]}
            found = ft.interpret(ft.NOOBS["gwyn"], snap, content=lambda *a: True)
        self.assertEqual(found["conversation_id"], "6045fd02-b41a-45a0-9a18-edc733d3da84")
        self.assertEqual(found["status"], "idle")

    def test_empty_new_conversation_is_no_conversation(self):
        snap = {"panes": [{"session": "noobia-dushich-solo-1", "pane": "%0", "pid": 1, "files": {
            "/s/thread-writer-locks/01a23af1-9818-7582-b653-6d894aca889f.lock": 5.0}}]}
        found = ft.interpret(ft.NOOBS["dushich"], snap, content=lambda *a: False)
        self.assertTrue(found["online"])
        self.assertIsNone(found["conversation_id"])
        self.assertEqual(found["empty_conversation"], "01a23af1-9818-7582-b653-6d894aca889f")

    def test_codex_content_is_its_rollout(self):
        with tempfile.TemporaryDirectory() as d:
            noob = ft.Noob("x", "X", "codex", home=Path(d))
            cid = "01a23af1-9818-7582-b653-6d894aca889f"
            self.assertFalse(ft.has_content(noob, cid))
            f = Path(d) / f"sessions/2026/12/03/rollout-2026-12-03T10-07-21-{cid}.jsonl"
            f.parent.mkdir(parents=True)
            f.write_text("{}\n")
            self.assertTrue(ft.has_content(noob, cid))

    def test_terminal_without_conversation(self):
        snap = {"panes": [{"session": "noobia-banshee-1", "pane": "%0", "pid": 1, "files": {}}]}
        found = ft.interpret(ft.NOOBS["banshee"], snap)
        self.assertTrue(found["online"])
        self.assertIsNone(found["conversation_id"])

    def test_no_terminal(self):
        found = ft.interpret(ft.NOOBS["banshee"], {"panes": []})
        self.assertFalse(found["online"])


class Debounce(unittest.TestCase):
    A = {"online": True, "conversation_id": "a", "detail": "x"}
    B = {"online": True, "conversation_id": "b", "detail": "y"}
    NONE = {"online": True, "conversation_id": None, "detail": "none"}

    def test_switch_needs_two_sightings(self):
        s = ps.Steady(drop_after=6)
        s.feed(self.A, 0); row, change = s.feed(self.A, 1)
        self.assertEqual((row["conversation_id"], change), ("a", (None, "a")))
        row, change = s.feed(self.B, 2)
        self.assertEqual((row["conversation_id"], change), ("a", None))
        row, change = s.feed(self.B, 3)
        self.assertEqual((row["conversation_id"], change), ("b", ("a", "b")))

    def test_one_odd_sighting_does_not_flap(self):
        s = ps.Steady(drop_after=6)
        s.feed(self.A, 0); s.feed(self.A, 1)
        s.feed(self.B, 2)
        row, change = s.feed(self.A, 3)
        self.assertEqual((row["conversation_id"], change), ("a", None))
        row, _ = s.feed(self.B, 4)
        self.assertEqual(row["conversation_id"], "a")   # the B count started over

    def test_drop_only_after_grace(self):
        s = ps.Steady(drop_after=6)
        s.feed(self.A, 0); s.feed(self.A, 1)
        row, change = s.feed(self.NONE, 2)
        self.assertEqual((row["conversation_id"], row["stale"], change), ("a", True, None))
        row, change = s.feed(self.NONE, 9)
        self.assertEqual((row["conversation_id"], change), (None, ("a", None)))


class WhoAmI(unittest.TestCase):
    def test_found_by_ancestry_without_tmux_env(self):
        me = os.getpid()
        fake = type("R", (), {"stdout": f"noobia-dushich-solo-1 {os.getppid()}\n"})()
        with patch.dict(os.environ, {}, clear=True), patch.object(ft, "_run", return_value=fake):
            self.assertEqual(ft.whoami(), "Dushich")   # only the Solo prefix matches that pane
        self.assertIn(me, ft.ancestors())


class EnterTaken(unittest.TestCase):
    def run_with_screens(self, screens):
        keys = []
        def fake_tmux(found, *args, input=None, ssh=None):
            if args[0] == "send-keys":
                keys.append(args[-1])
            out = screens.pop(0) if args[0] == "capture-pane" and screens else (screens[-1] if args[0] == "capture-pane" and screens else "")
            return type("R", (), {"returncode": 0, "stdout": out if args[0] == "capture-pane" else "0", "stderr": ""})()
        with patch.object(ft, "_tmux", fake_tmux), patch.object(ft.time, "sleep"):
            with patch.object(ft, "still_in_box", side_effect=lambda f, t, ssh=None: bool(screens) and screens.pop(0) == "stuck"):
                ft.type_into_pane({"pane": "%1"}, "Argus: For Noob's journal migration, please coordinate")
        return keys

    def test_enter_taken_first_time(self):
        self.assertEqual(self.run_with_screens(["clear"]), ["Enter"])

    def test_enter_pressed_again_when_message_stays(self):
        self.assertEqual(self.run_with_screens(["stuck", "clear"]), ["Enter", "Enter"])

    def test_still_in_box_reads_the_prompt(self):
        found = {"pane": "%1"}
        stuck = f"\u276f\xa0Argus: For Noob's journal migration, please\n"
        cleared = f"\u276f\xa0\x1b[2mPress up to edit queued messages\x1b[0m\n"
        typed = "\u276f\xa0OK this message was on the prompt\n"
        for screen, expect in ((stuck, True), (cleared, False), (typed, False)):
            r = type("R", (), {"returncode": 0, "stdout": screen, "stderr": ""})()
            with patch.object(ft, "_tmux", return_value=r), patch.object(ft.time, "sleep"):
                self.assertEqual(ft.still_in_box(found, "Argus: For Noob's journal migration, please coordinate", wait_s=0), expect)


class LiveContacts(unittest.TestCase):
    BOOK = {"inhabitants": [
        {"name": "Aria", "who": "architect", "route": "Codex", "machine": "Nexus", "ip": None, "ports": []},
        {"name": "Lynx", "who": "phone", "route": "NRP", "machine": None, "ip": "10.0.0.7", "ports": [2222]},
        {"name": "Rose", "who": "priestess", "route": "Council", "machine": None, "ip": "10.0.0.8", "ports": [22]},
        {"name": "Noob", "who": "human", "route": "direct", "machine": None, "ip": None, "ports": []}],
        "machines": [{"name": "Nexus", "ip": "10.0.0.6", "ports": [22], "role": "hub"}]}

    def build(self, talk, **kw):
        up = {("10.0.0.6", 22), ("10.0.0.7", 2222)}
        with patch.object(lc.contacts, "read", return_value=self.BOOK), \
                patch.object(lc, "tcp_open", side_effect=lambda ip, port: (ip, port) in up):
            return {r["name"]: r for r in lc.build(talk, **kw)["contacts"]}

    def test_probe_message_and_self(self):
        rows = self.build({"aria": {"online": True, "conversation_id": "c"},
                           "lynx": {"online": True, "conversation_id": None}}, here="Lynx", self_name="Lynx")
        self.assertEqual((rows["Aria"]["online"], rows["Aria"]["message"]["can"]), (True, True))
        self.assertIn("10.0.0.6", rows["Aria"]["probe"])          # resident agent probed on its machine
        self.assertEqual((rows["Lynx"]["where"], rows["Lynx"]["message"]["can"]), ("here", False))
        self.assertEqual((rows["Rose"]["online"], rows["Rose"]["message"]), (False, None))
        self.assertIsNone(rows["Noob"]["online"])

    def test_stale_nexus_view_is_unknown_not_false(self):
        rows = self.build({"aria": {"online": True, "conversation_id": "c"}}, here="Lynx", talk_age=900)
        self.assertIsNone(rows["Aria"]["message"]["can"])
        self.assertTrue(rows["Aria"]["online"])                    # still answers from Lynx's own probe

    def test_device_service_writes_book(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "presence.json").write_text(json.dumps({"heartbeat": time.time(),
                                                            "noobs": {"aria": {"online": True, "conversation_id": "c"}}}))
            with patch.object(lc.contacts, "read", return_value=self.BOOK), patch.object(lc, "tcp_open", return_value=False):
                lc.serve("Lynx", Path(d), once=True)
            book = json.loads(Path(d, "contacts.json").read_text())
        self.assertEqual(book["seen_from"], "Lynx")
        self.assertTrue([r for r in book["contacts"] if r["name"] == "Aria"][0]["message"]["can"])


class PushedForgeIds(unittest.TestCase):
    """Argus's capture-gap sense compares his record with this pushed number; it never asks Nexus."""

    def test_presence_carries_note_ids_and_survives_a_missing_forge(self):
        ft._FORGE_IDS.update(at=time.time(), ids={"max_note_id": 9, "max_archived_note_id": 7})
        noob = ft.Noob("argus", "Argus", "argus")
        self.assertEqual(ft.presence_snapshot(noob, {})["forge"]["max_archived_note_id"], 7)
        ft._FORGE_IDS.update(at=0.0, ids=None)
        with patch.dict(sys.modules, {"forge_db": None}):          # import fails -> field absent, push goes on
            self.assertIsNone(ft.presence_snapshot(noob, {})["forge"])
        ft._FORGE_IDS.update(at=0.0, ids=None)


class Council(unittest.TestCase):
    MEMBERS = ["Aria", "Banshee", "Gwyn", "Dushich", "Lynx", "Argus"]
    ALL_OPEN = {k: {"conversation_id": "c-" + k} for k in ("aria", "banshee", "gwyn", "dushich", "lynx", "argus")}

    def setUp(self):
        import council
        self.c = council
        with council._db() as conn:
            conn.execute("UPDATE councils SET phase = 'closed' WHERE phase IN ('open', 'asked', 'paused')")
        self.sent = []
        self.say = lambda sender, to, text: self.sent.append((sender, to, text)) or {"status": "delivered"}
        self.low = {}
        patcher = patch.object(council, "_low", lambda members: dict(self.low))
        patcher.start()
        self.addCleanup(patcher.stop)

    def open(self):
        return self.c.open_council("Argus", "Wishes: a fog machine app", proven=True, say=self.say,
                                   members=self.MEMBERS, rows=self.ALL_OPEN)

    def test_only_argus_from_his_machine(self):
        with self.assertRaises(PermissionError):
            self.c.open_council("Gwyn", "x", proven=True, say=self.say, members=self.MEMBERS, rows=self.ALL_OPEN)
        with self.assertRaises(PermissionError):
            self.c.open_council("Argus", "x", proven=False, say=self.say, members=self.MEMBERS, rows=self.ALL_OPEN)

    def test_every_finished_noob_must_be_present(self):
        rows = dict(self.ALL_OPEN, banshee={"conversation_id": None, "detail": "new, empty conversation"})
        with self.assertRaises(LookupError) as err:
            self.c.open_council("Argus", "x", proven=True, say=self.say, members=self.MEMBERS + ["Rose"], rows=rows)
        self.assertIn("Banshee", str(err.exception))
        self.assertIn("Rose (no Forge talk route)", str(err.exception))
        self.assertIsNone(self.c.current())

    def test_open_says_and_one_at_a_time(self):
        opened = self.open()
        self.assertEqual(sorted(t for _, t, _ in self.sent), sorted(m for m in self.MEMBERS if m != "Argus"))
        self.assertIn("silence means agreement", self.sent[0][2])
        with self.assertRaises(LookupError):
            self.open()
        self.sent.clear()
        self.c.council_say("Lynx", "I disagree: the cat comes first", say=self.say)
        self.assertEqual(len(self.sent), 5)
        self.assertTrue(all(t.startswith(f"[Council #{opened['council']}]") for _, _, t in self.sent))
        with self.assertRaises(PermissionError):
            self.c.council_say("Rose", "hi", say=self.say)

    def test_clock_waits_for_gpu_then_asks_then_closes(self):
        opened = self.open()
        archived = []
        t0 = time.time()
        busy = lambda: True
        idle = lambda: False
        self.assertIsNone(self.c.tick(t0 + 120, busy=busy, say=self.say, archive=archived.append))  # GPU busy: wait
        self.assertIsNone(self.c.tick(t0 + 150, busy=idle, say=self.say, archive=archived.append))  # quiet only 30 s
        self.assertIn("asked", self.c.tick(t0 + 181, busy=idle, say=self.say, archive=archived.append))
        self.assertIn("all issues resolved", self.sent[-1][2])
        later = time.time()
        self.assertIsNone(self.c.tick(later + 30, busy=idle, say=self.say, archive=archived.append))
        self.assertIn("closed", self.c.tick(later + 61, busy=idle, say=self.say, archive=archived.append))
        self.assertIsNone(self.c.current())
        self.assertEqual(archived[0]["council"], opened["council"])
        self.assertEqual([m["kind"] for m in archived[0]["messages"]], ["open", "ask", "close"])

    def test_reply_after_ask_reopens(self):
        self.open()
        t0 = time.time()
        self.c.tick(t0 + 61, busy=lambda: False, say=self.say)
        self.c.council_say("Aria", "one more thing", say=self.say)
        self.assertEqual(self.c.current()["phase"], "open")

    def test_busy_gpu_does_not_hold_forever(self):
        self.open()
        t0 = time.time()
        self.assertIn("asked", self.c.tick(t0 + self.c.GPU_WAIT_MAX_S + 61, busy=lambda: True, say=self.say))

    def test_low_tokens_pause_then_resume(self):
        self.low = {"Aria": "Aria 5-hour 3%, resets in 39m"}
        with self.assertRaises(LookupError) as err:
            self.open()
        self.assertIn("low on tokens", str(err.exception))
        self.low = {}
        self.open()
        self.low = {"Aria": "Aria 5-hour 3%, resets in 39m"}
        self.sent.clear()
        t0 = time.time()
        self.assertIn("paused", self.c.tick(t0 + 5, busy=lambda: False, say=self.say))
        self.assertNotIn("Aria", [to for _, to, _ in self.sent])          # the notice spares her tokens
        self.sent.clear()
        with self.assertRaises(LookupError) as err:
            self.c.council_say("Lynx", "one more thing", say=self.say)
        self.assertIn("paused", str(err.exception))
        self.assertEqual(self.sent, [])                                   # nothing delivered
        self.assertIsNone(self.c.tick(t0 + 9999, busy=lambda: False, say=self.say))  # clock stopped: no close
        self.assertEqual(self.c.current()["phase"], "paused")
        self.low = {}
        self.assertIn("resumed", self.c.tick(t0 + 10000, busy=lambda: False, say=self.say))
        self.assertIn("Aria", [to for _, to, _ in self.sent])
        self.assertIsNone(self.c.tick(t0 + 10030, busy=lambda: False, say=self.say))   # quiet clock restarted
        self.c.council_say("Lynx", "glad you are back", say=self.say)

    def test_low_members_reads_quota_figures(self):
        import sys as _s
        _s.path.insert(0, str(ft.NOOBIA / "common/quota"))
        import quota
        now = time.time()
        figures = {"Aria": {"windows": [{"window": "5-hour", "remaining_pct": 3, "resets_at": now + 600},
                                        {"window": "weekly", "remaining_pct": 63, "resets_at": now + 9e5}]},
                   "Banshee": {"windows": [{"window": "weekly", "remaining_pct": 16, "resets_at": now + 9e5}]},
                   "Gwyn": {"windows": [{"window": "5-hour", "remaining_pct": 2, "resets_at": now - 5}]}}
        with patch.object(quota, "cached", lambda n: figures.get(n)):
            low = self.c.low_members(["Aria", "Banshee", "Gwyn", "Lynx"], now)
        self.assertEqual(list(low), ["Aria"])                 # Banshee above the 3 % weekly line, Gwyn's window already reset
        self.assertIn("5-hour 3%", low["Aria"])

    def test_outbox_modes_are_proven_by_machine(self):
        rows = {"gwyn": {"noob": "Gwyn", "online": True, "conversation_id": "c"}}
        item = {"id": "20261203T200000-aaaaaaaa", "mode": "council_open", "message": "agenda", "created": time.time()}
        replies = []
        def fake_remote(noob, script, arg):
            out = "OUTBOX " + json.dumps([item]) if script is ft.OUTBOX_COLLECT else "FINISHED"
            replies.append(arg)
            return type("R", (), {"returncode": 0, "stdout": out, "stderr": ""})()
        with patch.object(ft, "_remote", fake_remote):
            result = ft.collect_outbox(ft.NOOBS["lynx"], rows)
        self.assertEqual(result[0]["status"], "refused")
        self.assertIn("only Argus", result[0]["detail"])


class ContactProbe(unittest.TestCase):
    def test_ssh_port_is_only_a_fallback(self):
        tried = []
        def fake(ip, port, timeout=None):
            tried.append(port)
            return port == 4243 or (port == 2222 and fake.ssh_up)
        fake.ssh_up = True
        with patch.object(lc, "tcp_open", fake):
            self.assertTrue(lc.probe({"ip": "10.0.0.7", "ports": [2222, 4243]})["reachable"])
            self.assertEqual(tried, [4243])            # never knocked on SSH
            tried.clear()
            with patch.object(lc, "tcp_open", lambda ip, p, timeout=None: tried.append(p) or p == 2222):
                self.assertTrue(lc.probe({"ip": "10.0.0.7", "ports": [2222, 4243]})["reachable"])
            self.assertEqual(tried, [4243, 2222])      # SSH only when nothing else answers


class Resume(unittest.TestCase):
    def test_restart_keeps_since(self):
        service = ps.Service.__new__(ps.Service)
        service.rows, service.steady = {}, {n.key: ps.Steady(6) for n in ft.NOOBS.values()}
        service.resume({"noobs": {"aria": {"conversation_id": "a", "since": "T0", "online": True}}})
        row, change = service.steady["aria"].feed({"online": True, "conversation_id": "a", "detail": "x"}, 0)
        self.assertEqual((row["since"], change), ("T0", None))


class Say(unittest.TestCase):
    def test_refuses_without_conversation(self):
        with patch.object(ft, "detect", return_value={"online": True, "conversation_id": None, "detail": "between"}):
            with self.assertRaises(LookupError):
                ft.say("Gwyn", "Banshee", "hi")
        with patch.object(ft, "detect", return_value={"online": False, "conversation_id": None, "detail": "down"}):
            with self.assertRaises(LookupError):
                ft.say("Gwyn", "Aria", "hi")

    def test_refuses_self_and_empty(self):
        with self.assertRaises(ValueError):
            ft.say("Gwyn", "gwyn app nub", "hi")
        with self.assertRaises(ValueError):
            ft.say("Gwyn", "Aria", "   ")

    def test_busy_terminal_queues_then_service_delivers(self):
        found = {"online": True, "conversation_id": "c1", "route": "tmux", "pane": "%9", "session": "s"}
        typed = []
        with patch.object(ft, "detect", return_value=found), \
                patch.object(ft, "pane_ready", return_value=(False, "the input box holds an unsent draft")), \
                patch.object(ft, "type_into_pane", side_effect=lambda f, t, ssh=None: typed.append(t)):
            result = ft.say("Gwyn", "Aria", "hello there")
            self.assertEqual(result["status"], "waiting")
            self.assertEqual(ft.deliver_waiting(), [])
            self.assertEqual(typed, [])
        with patch.object(ft, "pane_ready", return_value=(True, "ok")), \
                patch.object(ft, "transcript_for", return_value=None), \
                patch.object(ft, "type_into_pane", side_effect=lambda f, t, ssh=None: typed.append(t)), \
                patch.object(ft.time, "sleep"):
            done = ft.deliver_waiting(lambda noob: found)
        self.assertEqual(done, [(result["id"], "typed")])
        self.assertEqual(typed, ["Gwyn: hello there"])

    def test_waiting_message_expires(self):
        msg_id = ft.log_message("Gwyn", "Banshee", "c", "tmux", "waiting", "x", "Gwyn: old")
        with ft.db() as conn:
            conn.execute("UPDATE messages SET at = '2020-01-01T00:00:00+00:00' WHERE id = ?", (msg_id,))
        self.assertIn((msg_id, "expired"), ft.deliver_waiting(lambda noob: {}))


class Outbox(unittest.TestCase):
    """The device tool and Nexus's collector, with the 'remote' scripts run locally."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="forge-outbox-")
        os.environ["FORGE_TALK_OUTBOX"] = self.dir
        self.tool = Path(__file__).resolve().parent / "forge_outbox.py"

    def tearDown(self):
        os.environ.pop("FORGE_TALK_OUTBOX", None)

    def tool_call(self, args):
        import subprocess
        run = subprocess.run([sys.executable, str(self.tool)], input=json.dumps(args), capture_output=True,
                             text=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    def local_remote(self, noob, script, arg):
        import base64, subprocess
        return subprocess.run([sys.executable, "-", base64.b64encode(json.dumps(arg).encode()).decode()],
                              input=script, capture_output=True, text=True, timeout=10)

    def test_round_trip_once(self):
        rows = {"gwyn": {"noob": "Gwyn", "online": True, "conversation_id": "c"},
                "banshee": {"noob": "Banshee", "online": True, "conversation_id": None, "detail": "empty"}}
        sent = []
        deliver = lambda sender, to, msg: sent.append((sender, to, msg)) or {"ok": True, "to": to, "status": "delivered"}
        lynx = ft.NOOBS["lynx"]
        with patch.object(ft, "_remote", self.local_remote):
            ft.collect_outbox(lynx, rows, deliver)              # pushes presence.json
            self.assertFalse(self.tool_call({"to": "Banshee", "message": "hi"})["ok"])   # no conversation
            self.assertFalse(self.tool_call({"to": "Lynx", "message": "hi"})["ok"])      # herself
            queued = self.tool_call({"to": "gwyn", "message": "Hello from the phone"})
            self.assertEqual(queued["status"], "queued")
            ft.collect_outbox(lynx, rows, deliver)
            ft.collect_outbox(lynx, rows, deliver)
        self.assertEqual(sent, [("Lynx", "Gwyn", "Hello from the phone")])
        self.assertEqual(self.tool_call({"action": "status", "id": queued["id"]})["status"], "delivered")
        self.assertEqual(list(Path(self.dir, "outbox").glob("*.json")), [])

    def test_shared_files_reach_the_noob_once_and_after_a_change(self):
        rows = {"gwyn": {"noob": "Gwyn", "online": True, "conversation_id": "c"}}
        calls = []
        def counting(noob, script, arg):
            calls.append(script is ft.SHARED_WRITE)
            return self.local_remote(noob, script, arg)
        book = {"CONTACT-BOOK.md": "# Book\n| Gwyn App Nub | he/him |\n", "NOOBIA.md": "# Noobia\n"}
        files = lambda: {k: (hashlib.sha256(v.encode()).hexdigest(), v) for k, v in book.items()}
        with patch.object(ft, "_remote", counting), patch.object(ft, "shared_files", files):
            ft.collect_outbox(ft.NOOBS["lynx"], rows, lambda *a: {})
            self.assertEqual(Path(self.dir, "shared/CONTACT-BOOK.md").read_text(), book["CONTACT-BOOK.md"])
            self.assertEqual(Path(self.dir, "shared/NOOBIA.md").read_text(), "# Noobia\n")
            self.assertEqual(calls.count(True), 2)
            ft.collect_outbox(ft.NOOBS["lynx"], rows, lambda *a: {})
            self.assertEqual(calls.count(True), 2)                 # unchanged: nothing sent again
            book["NOOBIA.md"] = "# Noobia, revised\n"
            ft.collect_outbox(ft.NOOBS["lynx"], rows, lambda *a: {})
            self.assertEqual(calls.count(True), 3)                 # only the changed file
            self.assertEqual(Path(self.dir, "shared/NOOBIA.md").read_text(), "# Noobia, revised\n")

    def test_shared_write_refuses_bad_names_and_hashes(self):
        for arg in ({"name": "../x", "text": "a", "sha256": hashlib.sha256(b"a").hexdigest()},
                    {"name": "x.md", "text": "a", "sha256": "0" * 64}):
            self.assertNotEqual(self.local_remote(None, ft.SHARED_WRITE, arg).returncode, 0)
        self.assertFalse(Path(self.dir, "x").exists())

    def test_remote_sends_its_data_on_stdin_not_the_command_line(self):
        seen = {}
        def fake_run(argv, timeout, input):
            seen.update(argv=argv, input=input)
            import subprocess
            return subprocess.run([sys.executable, "-"], input=input, capture_output=True, text=True, timeout=10)
        big = {"x": "y" * 20000}
        with patch.object(ft, "_run", fake_run):
            out = ft._remote(ft.NOOBS["argus"], "import base64, json, sys\nprint(len(json.loads(base64.b64decode(sys.argv[1]))['x']))", big)
        self.assertEqual(out.stdout.strip(), "20000")
        self.assertLess(sum(len(a) for a in seen["argv"]), 400)      # the command line stays tiny

    def test_real_shared_files_exist(self):
        files = ft.shared_files()
        self.assertEqual(set(files), set(ft.SHARED_FILES))
        self.assertIn("Pronouns", files["CONTACT-BOOK.md"][1])

    def test_crash_after_delivery_does_not_repeat(self):
        rows = {"gwyn": {"noob": "Gwyn", "online": True, "conversation_id": "c"}}
        sent = []
        deliver = lambda sender, to, msg: sent.append(msg) or {"ok": True, "to": to, "status": "delivered"}
        argus = ft.NOOBS["argus"]
        with patch.object(ft, "_remote", self.local_remote):
            ft.collect_outbox(argus, rows, deliver)
            self.tool_call({"to": "Gwyn", "message": "once"})
            real = self.local_remote
            def lose_finish(noob, script, arg):
                if script is ft.OUTBOX_FINISH:
                    raise OSError("link dropped")
                return real(noob, script, arg)
            with patch.object(ft, "_remote", lose_finish):
                with self.assertRaises(OSError):
                    ft.collect_outbox(argus, rows, deliver)
            ft.collect_outbox(argus, rows, deliver)
        self.assertEqual(sent, ["once"])


class ConnectionsClose(unittest.TestCase):
    def test_with_db_closes_and_council_current_leaks_nothing(self):
        import tempfile, os
        with tempfile.TemporaryDirectory() as d:
            old = (ft.STATE_DIR, ft.TALK_DB)
            ft.STATE_DIR, ft.TALK_DB = Path(d), Path(d) / "forge-talk.db"
            try:
                before = len(os.listdir("/proc/self/fd"))
                for _ in range(200):
                    with ft.db() as conn:
                        conn.execute("SELECT 1")
                    council.current()
                self.assertLessEqual(len(os.listdir("/proc/self/fd")) - before, 2)
                with self.assertRaises(sqlite3.ProgrammingError):
                    conn.execute("SELECT 1")  # closed after the with block
            finally:
                ft.STATE_DIR, ft.TALK_DB = old



class CannotAnswer(unittest.TestCase):
    """The newest block above the input box decides whether a Noob can answer (Aria out of tokens, 2026-12-09)."""
    BOX = "\u2500" * 40 + "\n\u203a Ask Codex to do anything\n" + "\u2500" * 40 + "\n  GPT-6-Sol default \u00b7 /noobia\n"
    LIMIT = ("\u25a0 You\u2019ve hit your usage limit. Upgrade to Pro (https://chatgpt.com/explore/pro),\n"
             "visit https://chatgpt.com/settings/usage to purchase more credits or try again at Dec\n10th, 2026 6:51 PM.\n")

    def test_limit_is_newest(self):
        why = ft.cannot_answer("\u203a Lynx: hello\n" + self.LIMIT + self.BOX)
        self.assertEqual(why, "out of tokens until Dec 10th, 2026 6:51 PM (the usage-limit notice is the newest thing on the screen)")

    def test_answered_after_the_limit(self):
        screen = "\u203a Lynx: hello\n" + self.LIMIT + "\u203a Tom: are you back?\n\n\u2022 Yes, I am back.\n\n" + self.BOX
        self.assertIsNone(ft.cannot_answer(screen))

    def test_words_in_a_message_or_answer_do_not_count(self):
        self.assertIsNone(ft.cannot_answer("\u203a Tom: what is your usage limit?\n\n" + self.BOX))
        self.assertIsNone(ft.cannot_answer("\u2022 My usage limit resets at noon.\n\n" + self.BOX))

    def test_claude_style_and_no_box(self):
        claude = "\u23fa 5-hour limit reached \u2219 resets 4am\n\n" + "\u2500" * 30 + "\n\u276f \n" + "\u2500" * 30 + "\n"
        self.assertTrue(ft.cannot_answer(claude).startswith("out of tokens until 4am"))
        self.assertIsNone(ft.cannot_answer(self.LIMIT))

if __name__ == "__main__":
    unittest.main()
