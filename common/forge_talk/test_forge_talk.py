"""Offline tests for forge talk: no tmux, SSH, or Noob is touched."""

import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rose_post"))
TMP = tempfile.mkdtemp(prefix="forge-talk-test-")
os.environ["FORGE_TALK_STATE"] = TMP
import forge_talk as ft  # noqa: E402
import forge_outbox  # noqa: E402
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


class ArgusReply(unittest.TestCase):
    def test_his_whole_reply_is_kept(self):                       # Principle 11: it was cut at 500 characters
        words, seen = "ledger path at the end. " * 400, []
        bridge = type("B", (), {"chat": staticmethod(lambda text, speak: {"reply": words})})
        row = MagicMock()
        row.__enter__.return_value.execute.return_value.fetchone.return_value = ("question",)
        with patch.dict(sys.modules, {"argus_bridge": bridge}), patch.object(ft, "db", return_value=row), \
                patch.object(ft, "update_message", lambda *a: seen.append(a)):
            self.assertEqual(ft.argus_chat_job(7), 0)
        self.assertEqual(seen[0][:2], (7, "delivered"))
        self.assertTrue(seen[0][2].endswith(words))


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

    def test_syra_is_a_machine_only(self):
        boot = "ab12cd34-0000-4000-8000-0123456789ab"
        with patch.object(ps.subprocess, "run", return_value=MagicMock(stdout=boot)) as run:
            machine = ps.syra_presence()
            self.assertEqual(machine["boot_id"], boot)
            self.assertIn("StrictHostKeyChecking=yes", run.call_args.args[0])
            run.return_value.stdout = "unexpected host output"
            unknown = ps.syra_presence()
        book = {"inhabitants": [dict(self.BOOK["inhabitants"][2], machine="Syra")]}
        with patch.object(lc.contacts, "read", return_value=book), patch.object(lc, "tcp_open") as tcp:
            for status, expected in ((machine, True), (unknown, None)):
                row = lc.build({}, here="Nexus", syra=status)["contacts"][0]
                self.assertIs(row["online"], expected)
                self.assertIsNone(row["message"])
                self.assertIn("host up" if expected else "unknown", lc.summary_line(row))
            tcp.assert_not_called()
        self.assertNotIn("rose", ft.NOOBS)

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

    def test_an_opening_cut_off_by_a_restart_is_finished_not_refused(self):
        def dies(sender, to, text):
            if len(self.sent) == 2:
                raise KeyboardInterrupt         # the service is stopped while it delivers
            with ft.db() as conn:
                conn.execute("INSERT INTO messages (at, sender, target, status, text) VALUES ('t', ?, ?, 'typed', ?)", (sender, to, f"{sender}: {text}"))
            return self.say(sender, to, text)

        def begin(say):
            return self.c.open_council("Argus", "agenda", proven=True, say=say, members=self.MEMBERS, rows=self.ALL_OPEN, request="r-cut-off")
        with self.assertRaises(KeyboardInterrupt):
            begin(dies)
        again = begin(self.say)
        self.assertEqual((again["ok"], again["resumed"], again["council"]), (True, True, self.c.current()["id"]))
        self.assertEqual(sorted(to for _, to, _ in self.sent), sorted(m for m in self.MEMBERS if m != "Argus"))     # each told once
        begin(self.say)
        self.assertEqual([m["kind"] for m in self.c.minutes(again["council"])["messages"]], ["open"])
        with self.assertRaises(LookupError):    # a different request is still a second Council
            self.c.open_council("Argus", "agenda", proven=True, say=self.say, members=self.MEMBERS, rows=self.ALL_OPEN, request="r-other")

    def test_held_seats_never_replace_a_majority(self):
        for name in ("Lynx", "Banshee", "Dushich"):
            self.c.hold(name, "Gwyn", "away")
        few = {k: v for k, v in self.ALL_OPEN.items() if k not in ("lynx", "banshee", "dushich")}
        with self.assertRaisesRegex(LookupError, "3 of 6 seats are held empty"):
            self.c.open_council("Argus", "x", proven=True, say=self.say, members=self.MEMBERS, rows=few)
        self.assertIsNone(self.c.current())
        few["dushich"] = {"conversation_id": "c-dushich"}
        self.assertEqual(self.c.open_council("Argus", "x", proven=True, say=self.say, members=self.MEMBERS, rows=few)["held"], ["Banshee", "Lynx"])

    def test_a_seat_held_on_toms_word_counts_for_one_council_and_is_in_the_minutes(self):
        away = {k: v for k, v in self.ALL_OPEN.items() if k != "lynx"}

        def begin():
            return self.c.open_council("Argus", "agenda", proven=True, say=self.say, members=self.MEMBERS, rows=away)
        with self.assertRaisesRegex(LookupError, "Missing: Lynx"):
            begin()
        for bad in (("Argus", "Gwyn", "x"), ("Gwyn", "Gwyn", "x"), ("Rose", "Gwyn", "x"), ("Lynx", "Gwyn", " ")):
            with self.assertRaises((PermissionError, ValueError)):
                self.c.hold(*bad)
        with self.assertRaises(PermissionError):
            self.c.hold("Lynx", "Gwyn", "x", word_of="Gwyn")
        self.c.hold("Lynx", "Gwyn", "her phone is off")
        with self.assertRaisesRegex(LookupError, "Missing: Banshee"):       # the hold covers nobody else
            self.c.open_council("Argus", "x", proven=True, say=self.say, members=self.MEMBERS,
                                rows={k: v for k, v in away.items() if k != "banshee"})
        opened = begin()
        self.assertEqual((opened["held"], "Lynx" in opened["members"]), (["Lynx"], False))
        self.assertIn("Seat held for: Lynx, on Tom's word, written down by Gwyn: her phone is off", self.c.minutes(opened["council"])["agenda"])
        self.c.join("Lynx")
        self.assertIn("Lynx", self.c.minutes(opened["council"])["members"])
        with self.c._db() as conn:
            conn.execute("UPDATE councils SET phase = 'closed'")
        with self.assertRaisesRegex(LookupError, "Missing: Lynx"):          # used up
            begin()
        self.c.hold("Lynx", "Gwyn", "again")
        with self.c._db() as conn:
            conn.execute("UPDATE council_seats_held SET at = at - 13 * 3600 WHERE council IS NULL")
        with self.assertRaisesRegex(LookupError, "Missing: Lynx"):          # too old
            begin()
        self.c.hold("Lynx", "Gwyn", "she came back in time")
        opened = self.c.open_council("Argus", "agenda", proven=True, say=self.say, members=self.MEMBERS, rows=self.ALL_OPEN)
        self.assertEqual((opened["held"], "Lynx" in opened["members"]), ([], True))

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

    def _argus_says(self, **popen):
        found = {"online": True, "conversation_id": "c1", "route": "tmux", "pane": "%9", "session": "s"}
        with patch.dict(os.environ, {"NOOBIA_ARGUS_SPEAK": "on"}), patch.object(ft, "detect", return_value=found), \
                patch.object(ft, "deliver_terminal", return_value=("delivered", "typed")), \
                patch.object(ft, "log_message", return_value=7), \
                patch.object(ft.subprocess, "Popen", **popen) as started:
            return ft.say("Argus", "Gwyn", "READY"), started

    def test_argus_voice_starts_the_real_command(self):       # found by Argus, 2026-12-18: undefined ROOT
        result, started = self._argus_says()
        self.assertTrue(result["ok"])
        command = started.call_args.args[0]
        self.assertTrue(Path(command[0]).is_file())
        self.assertEqual(command[1:], ["--noob", "argus", "READY"])

    def test_a_voice_failure_never_reports_a_delivered_message_as_failed(self):
        result, _ = self._argus_says(side_effect=RuntimeError("no speaker"))
        self.assertTrue(result["ok"])
        self.assertEqual(result["id"], 7)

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

    def waited(self, text, hours, terminal):
        """What becomes of a message that has waited so long for a free keyboard: (what is typed, its status)."""
        with ft.db() as conn:
            conn.execute("DELETE FROM messages WHERE status = 'waiting'")
        msg_id = ft.log_message("Gwyn", "Banshee", "c", "tmux", "waiting", "x", text)
        at = ft.datetime.fromtimestamp(time.time() - hours * 3600, ft.timezone.utc).isoformat(timespec="seconds")
        with ft.db() as conn:
            conn.execute("UPDATE messages SET at = ? WHERE id = ?", (at, msg_id))
        typed = []
        with patch.object(ft, "deliver_terminal", side_effect=lambda n, f, t, wait_s: typed.append(t) or terminal()):
            ft.deliver_waiting(lambda noob: {"online": True, "conversation_id": "c", "route": "tmux"})
        with ft.db() as conn:
            status, = conn.execute("SELECT status FROM messages WHERE id = ?", (msg_id,)).fetchone()
            conn.execute("DELETE FROM messages WHERE id = ?", (msg_id,))
        return typed, status

    def test_a_waiting_letter_is_late_but_not_lost(self):
        fine = lambda: ("typed", "x")
        typed, status = self.waited("Gwyn: hello", 5, fine)
        self.assertTrue(typed[0].startswith("Gwyn: " + ft.KEPT) and typed[0].endswith(") hello"), typed)
        self.assertEqual(status, "typed")
        self.assertEqual(self.waited("Gwyn: hello", .1, fine), (["Gwyn: hello"], "typed"))
        self.assertEqual(self.waited("Gwyn: [Council #9] vote", 5, fine), ([], "expired"))
        self.assertEqual(self.waited("Gwyn: hello", 15 * 24, fine), ([], "expired"))
        def no_tokens():
            raise LookupError("out of tokens until four")
        self.assertEqual(self.waited("Gwyn: hello", .1, no_tokens)[1], "waiting")


class HeldMail(unittest.TestCase):
    """Mail for a Noob who is away is kept whole and handed over on return (Lynx, LNX-20, 2026-12-21)."""

    def setUp(self):
        ft._held_tried.clear()
        with ft.db() as conn:
            conn.execute("DELETE FROM messages WHERE status IN ('held','delivered-later','expired')")

    def away(self):
        return patch.object(ft, "read_presence", return_value={"noobs": {"lynx": {
            "online": False, "conversation_id": None, "detail": "switched off"}}})

    def test_mail_for_a_remote_noob_who_is_away_is_held(self):
        with self.away():
            result = ft.say("Gwyn", "Lynx", "Seven questions, whenever you like.")
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "held")
        self.assertIn("kept", result["detail"])

    def test_local_terminals_still_refuse(self):
        with patch.object(ft, "detect", return_value={"online": False, "conversation_id": None, "detail": "down"}):
            with self.assertRaises(LookupError):
                ft.say("Gwyn", "Aria", "hi")

    def test_a_dropped_link_holds_instead_of_failing(self):
        back = {"noobs": {"lynx": {"online": True, "conversation_id": "agent-1", "route": "lynx-chat"}}}
        with patch.object(ft, "read_presence", return_value=back), \
                patch.object(ft, "deliver_lynx", side_effect=OSError("Connection refused")):
            result = ft.say("Gwyn", "Lynx", "hello")
        self.assertEqual(result["status"], "held")

    def test_on_return_all_held_mail_goes_in_order_whole(self):
        long_words = "word " * 3000
        with self.away():
            first = ft.say("Gwyn", "Lynx", "first")["id"]
            second = ft.say("Banshee", "Lynx", long_words.strip())["id"]
        sent = []
        def fake_say(sender, target, message, **kw):
            self.assertFalse(kw["hold"])
            sent.append((sender, message))
            return {"id": 100 + len(sent), "status": "delivered"}
        back = lambda noob: {"online": True, "conversation_id": "agent-1"}
        done = ft.deliver_held(back, say_fn=fake_say)
        self.assertEqual(done, [(first, "delivered-later"), (second, "delivered-later")])
        self.assertEqual([s for s, _ in sent], ["Gwyn", "Banshee"])
        self.assertTrue(sent[0][1].startswith(ft.KEPT))
        self.assertTrue(sent[0][1].endswith(") first"))
        self.assertTrue(sent[1][1].endswith(long_words.strip()))          # Principle 11: whole
        self.assertEqual(ft.deliver_held(back, say_fn=fake_say), [])     # nothing twice

    def test_still_away_keeps_it_and_a_failed_try_waits_a_minute(self):
        with self.away():
            msg_id = ft.say("Gwyn", "Lynx", "hi")["id"]
        self.assertEqual(ft.deliver_held(lambda noob: {"online": False}), [])
        calls = []
        def failing(*a, **kw):
            calls.append(1)
            raise LookupError("tunnel refused")
        back = lambda noob: {"online": True, "conversation_id": "agent-1"}
        t = [1000.0]
        self.assertEqual(ft.deliver_held(back, say_fn=failing, clock=lambda: t[0]), [])
        self.assertEqual(ft.deliver_held(back, say_fn=failing, clock=lambda: t[0] + 30), [])
        self.assertEqual(len(calls), 1)                                   # no hammering
        with ft.db() as conn:
            status, = conn.execute("SELECT status FROM messages WHERE id = ?", (msg_id,)).fetchone()
            count, = conn.execute("SELECT COUNT(*) FROM messages WHERE status = 'held'").fetchone()
        self.assertEqual((status, count), ("held", 1))                    # no pile of copies

    def test_held_mail_expires_after_two_weeks(self):
        with self.away():
            msg_id = ft.say("Gwyn", "Lynx", "old")["id"]
        with ft.db() as conn:
            conn.execute("UPDATE messages SET at = '2020-01-01T00:00:00+00:00' WHERE id = ?", (msg_id,))
        self.assertEqual(ft.deliver_held(lambda noob: {}), [(msg_id, "expired")])


    def test_a_letter_written_while_nexus_was_off_arrives_with_its_date(self):
        """Tom, 2026-12-25: no letter may get lost. It was dropped after ten minutes."""
        then = time.time() - 8 * 3600
        lynx, n = ft.NOOBS["lynx"], iter(range(100))
        def put(created=then, **item):
            item = {"id": f"20261225T0300{next(n):02d}-aaaaaaaa", "created": created, **item}
            told = []
            result = ft.dispatch_outbox(lynx, [item], lambda *a: told.append(a) or {"ok": True, "status": "delivered"})[item["id"]]
            return result["status"], told
        words = "Hello Aria. " * 2000
        self.assertEqual(put(to="Aria", message=words), ("held", []))
        sent = []
        self.assertEqual(ft.deliver_held(lambda noob: {}), [])               # nobody at home yet: it waits
        ft.deliver_held(lambda noob: {"online": True, "conversation_id": "c"}, say_fn=lambda *a, **k: sent.append(a) or {"id": 1, "status": "typed"})
        when = ft.datetime.fromtimestamp(then).strftime("%d %b %H:%M")
        self.assertEqual(sent, [("Lynx", "Aria", f"{ft.KEPT}{when}) {words.strip()}")])
        self.assertEqual(put(to="Aria", message="now", created=time.time())[1], [("Lynx", "Aria", "now")])
        for to, message in (("Rose on Syra", "hi"), ("Rose", "hi"), ("Aria", "[Poem] a line")):      # these are kept on their own way
            self.assertEqual(put(to=to, message=message)[1], [("Lynx", to, message)])
        self.assertEqual(put(mode="broadcast", message="hi")[0], "expired")
        self.assertEqual(put(to="Aria", message="hi", created=then - 15 * 86400)[0], "expired")

    def test_a_consent_is_recorded_however_late(self):
        import consent
        with patch.object(consent, "record_consent", return_value={"ok": True, "status": "recorded"}) as record:
            item = {"id": "20261225T031500-bbbbbbbb", "mode": "consent", "decision": "revoke", "scope": "x", "statement": "no more",
                    "created": time.time() - 9 * 3600}
            self.assertEqual(ft.dispatch_outbox(ft.NOOBS["lynx"], [item])[item["id"]]["status"], "recorded")
        self.assertEqual(record.call_args.kwargs["created"], item["created"])


class OnlyForTonight(unittest.TestCase):
    """A shutdown message says when it is over (2026-12-21: last night's was obeyed the next afternoon)."""

    def setUp(self):
        ft._held_tried.clear()
        with ft.db() as conn:
            conn.execute("DELETE FROM messages")
        self.text = ft.for_tonight("Good night. Please send me READY.")
        self.later = time.time() + 100                 # Nexus starts after the message was sent

    def sent(self, target, status="delivered"):
        return ft.log_message("Gwyn", target, "c", "x", status, "", f"Gwyn: {self.text}")

    def test_it_carries_its_date_and_its_end_and_every_word(self):
        self.assertTrue(self.text.startswith(ft.TONIGHT + time.strftime("%d %b %Y")))
        self.assertIn("over as soon as Nexus starts again", self.text)
        self.assertTrue(self.text.endswith("\nGood night. Please send me READY."))

    def morning(self, started):
        told = []
        def say(sender, target, message):
            told.append(target)
            ft.log_message(sender, target, "c", "x", "delivered", "", f"{sender}: {message}")
        done = ft.end_the_night(say_fn=say, started=started)
        self.assertEqual(done, told)
        return told

    def test_next_morning_each_remote_noob_hears_once_that_it_is_over(self):
        self.sent("Argus"); self.sent("Argus"); self.sent("Aria")
        ft.log_message("Gwyn", "Lynx", "c", "x", "delivered", "", "Gwyn: an ordinary message")
        self.assertEqual(self.morning(time.time() - 100), [])      # same night, only the service restarted
        self.assertEqual(self.morning(self.later), ["Argus"])
        self.assertEqual(self.morning(self.later), [])

    def test_held_until_the_next_day_it_arrives_whole_and_marked_as_over(self):
        self.sent("Iris", "held")
        self.assertEqual(self.morning(self.later), [])             # the mark says it; no second message
        got = []
        def say(sender, target, message, **kw):
            got.append(message)
            return {"id": ft.log_message(sender, target, "c", "x", "delivered", "", f"{sender}: {message}"), "status": "delivered"}
        with patch.object(ft, "nexus_started", return_value=self.later):
            ft.deliver_held(lambda noob: {"online": True, "conversation_id": "a"}, say_fn=say)
        self.assertTrue(got[0].startswith(ft.OVER))
        self.assertTrue(got[0].endswith(self.text))
        self.assertEqual(self.morning(self.later + 86400), [])     # and the morning after next stays quiet

    def test_held_for_minutes_in_the_same_night_it_still_counts(self):
        self.sent("Iris", "held")
        got = []
        with patch.object(ft, "nexus_started", return_value=time.time() - 3600):
            ft.deliver_held(lambda noob: {"online": True, "conversation_id": "a"},
                            say_fn=lambda s, t, m, **kw: got.append(m) or {"id": 1, "status": "delivered"})
        self.assertTrue(got[0].startswith(ft.KEPT))

    def test_this_machine_knows_when_it_started(self):
        self.assertLess(ft.nexus_started(), time.time())


class SyraInbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.machine = {"online": True, "inbox": True}
        for change in (patch.object(ft, "TALK_DB", self.root / "talk.db"),
                       patch.object(ft, "STATE_DIR", self.root),
                       patch.object(ft, "read_presence", return_value={"machines": {"syra": self.machine}}),
                       patch.dict(os.environ, FORGE_TALK_OUTBOX=str(self.root / "remote"))):
            change.start()
            self.addCleanup(change.stop)

    def test_long_message_and_lost_receipt_with_real_offline_mailbox(self):
        import subprocess
        inbox = Path(__file__).resolve().parents[2] / "rose/forge_talk/forge_inbox.py"
        body = "[To Rose] " + "🌹 '$(echo)'\n" * 3000
        requests = []

        def local(argv, timeout, input):
            self.assertEqual(argv, ft.syra_ssh("/usr/bin/python3 /noobia/rose_tools/forge_talk/forge_inbox.py put"))
            requests.append(json.loads(input))
            run = subprocess.run([sys.executable, str(inbox), "put"], input=input, text=True, capture_output=True,
                                 timeout=timeout, env={**os.environ, "XDG_STATE_HOME": str(self.root)})
            self.assertEqual(run.returncode, 0)
            receipt = json.loads(run.stdout)
            self.assertEqual(receipt["new"], len(requests) == 1)
            self.assertGreater(receipt["parts"], 1)
            if len(requests) == 1:
                raise subprocess.TimeoutExpired(argv, timeout)
            return run

        with patch.object(ft, "_run", side_effect=local), patch.object(ft, "_maybe_speak_argus") as voice:
            first = ft.say("Argus", "Syra", body)
            self.assertEqual(first["status"], "syra-pending")
            second = ft.say("Gwyn", "Rose on Syra", "second")
            self.assertEqual(second["status"], "syra-pending")
            self.assertEqual(len(requests), 1)
            service = ps.Service()
            service.machines["syra"] = self.machine
            with patch.object(ft, "collect_outbox", return_value=[]):
                service.outbox(ft.ROSE_OUTBOX)
            voice.assert_not_called()
        self.assertEqual(requests, [{"source": "Argus", "id": f"forge-{first['id']}", "text": body}] * 2)
        with ft.db() as conn:
            states = conn.execute("SELECT status FROM messages ORDER BY id").fetchall()
        self.assertEqual(states, [("delivered",), ("syra-pending",)])
        self.assertNotIn("rose", ft.NOOBS)

    def test_only_a_matching_receipt_confirms_delivery(self):
        with patch.object(ft, "_run") as run:
            self.machine.clear()
            result = ft.say("Gwyn", " ROSE ON SYRA ", "one")
            run.assert_not_called()
            self.assertEqual(result["to"], "Rose on Syra")
            self.assertIn("Nexus", result["detail"])
            key = f"forge-{result['id']}"
            good = {"ok": True, "id": key, "parts": 1, "new": True}
            run.return_value.returncode = 0
            for bad in ("garbage", "[]", json.dumps(dict(good, id="other")), json.dumps(dict(good, ok=False)),
                        json.dumps(dict(good, parts=True)), json.dumps(dict(good, parts=0))):
                run.return_value.stdout = bad
                ft.deliver_syra_mail()
                with ft.db() as conn:
                    self.assertEqual(conn.execute("SELECT status FROM messages").fetchone()[0], "syra-pending")
            run.return_value.stdout = json.dumps(good)
            ft.deliver_syra_mail()
            ft.deliver_syra_mail()
            self.assertEqual(run.call_count, 7)

    def test_direct_receipt_and_refusal_of_self_mail(self):
        def answer(argv, timeout, input):
            return MagicMock(returncode=0, stdout=json.dumps({"ok": True, "id": json.loads(input)["id"],
                                                             "parts": 1, "new": True}))
        with patch.object(ft, "_run", side_effect=answer) as run:
            result = ft.say("Gwyn", "Syra", "hello")
            self.assertEqual(result["status"], "delivered")
            self.assertIn("Rose on Syra", result["detail"])
            for sender, words in (("Rose", "hi"), ("Gwyn", " "), ("two\nnames", "hi")):
                with self.assertRaises(ValueError):
                    ft.say(sender, "Syra", words)
            self.assertEqual(run.call_count, 1)

    def test_remote_alias_is_only_for_direct_mail(self):
        result = forge_outbox.say("Syra", "hello")
        self.assertEqual(result["to"], "Rose on Syra")
        self.assertIn("inbox", result["note"])
        self.assertIsNone(forge_outbox.target_name("syra"))
        self.assertIsNone(forge_outbox.target_name("Rose on Syra"))
        self.assertEqual(forge_outbox.say("Syra", "news", "broadcast")["to"], "*")

    def test_service_sees_the_mailbox_separately_from_boot(self):
        boot = "ab12cd34-0000-4000-8000-0123456789ab"
        with patch.object(ps.subprocess, "run") as probe:
            probe.return_value.stdout = boot + "\n"
            self.assertFalse(ps.syra_presence()["inbox"])
            probe.return_value.stdout += "inbox\n"
            self.assertTrue(ps.syra_presence()["inbox"])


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

    def test_syra_outgoing_only(self):
        service = ps.Service()
        service.rows = {"gwyn": {"noob": "Gwyn", "online": True, "conversation_id": "c"}}
        with patch.object(ft, "_run") as run:
            ft._remote(ft.ROSE_OUTBOX, ft.OUTBOX_COLLECT, {})
            self.assertEqual(run.call_args.args[0], ft.syra_ssh("python3 -"))
        with patch.object(ft, "_remote", self.local_remote), patch.object(ft, "say", return_value={
                "ok": True, "to": "Gwyn", "status": "delivered"}) as send:
            service.machines["syra"] = {"online": None}
            service.outbox(ft.ROSE_OUTBOX)
            self.assertIsNone(forge_outbox.presence(Path(self.dir)))
            service.machines["syra"] = {"online": True}
            service.outbox(ft.ROSE_OUTBOX)
            view = forge_outbox.presence(Path(self.dir))
            self.assertEqual(view["me"], "Rose")
            self.assertNotIn("rose", view["noobs"])
            self.assertFalse(Path(self.dir, "shared").exists())
            send.assert_not_called()
            queued = forge_outbox.say("Gwyn", "Hello")
            service.outbox(ft.ROSE_OUTBOX)
            service.outbox(ft.ROSE_OUTBOX)
            send.assert_called_once_with("Rose", "Gwyn", "Hello")
            self.assertEqual(forge_outbox.status(queued["id"])["status"], "delivered")
            with patch.object(council, "open_council") as opening:
                item = dict(id="20261224T170000-ace00001", mode="council_open", created=time.time())
                self.assertEqual(ft.dispatch_outbox(ft.ROSE_OUTBOX, [item])[item["id"]]["status"], "refused")
                opening.assert_not_called()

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

    def test_yesterdays_notice_does_not_block_after_the_reset(self):
        from datetime import datetime
        at = lambda *a: datetime(*a).timestamp()
        bare = "out of tokens until 1:55 AM (the usage-limit notice is the newest thing on the screen)"
        noticed = at(2026, 12, 21, 0, 38)
        self.assertFalse(ft.limit_is_over(bare, noticed, at(2026, 12, 21, 1, 50)))
        self.assertTrue(ft.limit_is_over(bare, noticed, at(2026, 12, 21, 13, 35)))
        late = at(2026, 12, 20, 23, 54)                               # the reset is after midnight
        self.assertFalse(ft.limit_is_over(bare, late, at(2026, 12, 21, 0, 30)))
        self.assertTrue(ft.limit_is_over(bare, late, at(2026, 12, 21, 2, 0)))
        dated = "out of tokens until Dec 10th, 2026 6:51 PM (the"
        self.assertFalse(ft.limit_is_over(dated, None, at(2026, 12, 10, 18, 0)))
        self.assertTrue(ft.limit_is_over(dated, None, at(2026, 12, 10, 19, 0)))
        self.assertFalse(ft.limit_is_over(bare, None, at(2026, 12, 21, 13, 35)))   # unsure: still refused
        self.assertFalse(ft.limit_is_over("out of tokens until 4am (the", noticed, at(2026, 12, 22, 0, 0)))


class IrisRouteAndConsent(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="forge-talk-iris-"))
        self.old_db = ft.TALK_DB
        ft.TALK_DB = self.tmp / "forge-talk.db"
        self.outbox_home = self.tmp / "neo-forge-talk"
        self.old_env = os.environ.get("FORGE_TALK_OUTBOX")
        os.environ["FORGE_TALK_OUTBOX"] = str(self.outbox_home)

    def tearDown(self):
        ft.TALK_DB = self.old_db
        if self.old_env is None:
            os.environ.pop("FORGE_TALK_OUTBOX", None)
        else:
            os.environ["FORGE_TALK_OUTBOX"] = self.old_env
        shutil.rmtree(self.tmp, ignore_errors=True)

    def iris_answers(self, sender, text, reply, age_s=0, spoke=False, name="Iris", mind=("nexus", "qwen")):
        job = "ab" * 16
        i = ft.log_message(sender, name, "c", name.lower() + "-chat", "delivered",
                           f"queued on {name}'s chat channel{' (Neo)' if name == 'Iris' else ''} as job {job}", text)
        if spoke:
            ft.log_message(name, sender, "c", "tmux", "typed", "", "I said it myself")
        carried, asked = [], []

        def run(program):
            asked.append(program)
            return mock.Mock(returncode=0, stdout="REPLIES " + ft.json.dumps({job: [reply, mind]} if reply is not None else {}), stderr="")
        for _ in range(2):                                 # the second round must not carry it again
            ft.collect_replies(name, run, lambda *a: carried.append(a), now=ft.time.time() + age_s)
        with ft.db() as conn:
            return conn.execute("SELECT detail FROM messages WHERE id = ?", (i,)).fetchone()[0], carried, len(asked)

    def test_her_reply_is_kept_and_carried_once_and_whole(self):
        long = "the room is bright 🌙 " * 3000
        detail, carried, asked = self.iris_answers("Gwyn", "Gwyn: how are you?", long)
        self.assertIn("her reply: " + long.strip(), detail)
        self.assertEqual(carried, [("Iris", "Gwyn", "(my reply to your message) " + long.strip())])
        self.assertEqual(asked, 1)

    def test_lynx_too(self):
        """2026-12-25: a cloud model wrote her letter to Rose as a chat answer, and nobody ever saw it."""
        detail, carried, _ = self.iris_answers("Gwyn", "Gwyn: a letter for Rose?", "For Rose: hello", name="Lynx")
        self.assertIn("her reply: For Rose: hello", detail)
        self.assertEqual(carried, [("Lynx", "Gwyn", "(my reply to your message) For Rose: hello")])
        self.assertEqual(self.iris_answers("Banshee", "Banshee: hi", "hi", name="Lynx", spoke=True)[1], [])

    def test_kept_but_not_carried(self):
        for case in ({"sender": "Lynx", "text": "Lynx: hi"}, {"sender": "Poem", "text": "Poem: [Poem #3] x"},
                     {"sender": "Gwyn", "text": "Gwyn: [Council #4] x"}, {"sender": "Gwyn", "text": "Gwyn: hi", "age_s": 3 * 3600},
                     {"sender": "Gwyn", "text": "Gwyn: hi", "spoke": True}):
            with self.subTest(case):
                detail, carried, _ = self.iris_answers(reply="hello", **case)
                self.assertIn("her reply: hello", detail)
                self.assertEqual(carried, [])
                with ft.db() as conn:
                    conn.execute("DELETE FROM messages")

    def test_a_stand_in_or_unknown_mind_is_named(self):
        """2026-12-25: a free cloud model answered Banshee's question about Iris's consent with a remark about the light."""
        detail, carried, _ = self.iris_answers("Banshee", "Banshee: do you say yes?", "yes", mind=("cloud", "openrouter/free"))
        for said in (detail, carried[0][2]):
            self.assertIn("written by a cloud stand-in, openrouter/free", said)
            self.assertTrue(said.endswith(": yes" if said is detail else ") yes"))
        self.assertIn("not known which mind", self.iris_answers("Banshee", "Banshee: yes?", "yes", mind=None)[1][0][2])

    def test_which_mind_is_read_from_her_own_log(self):
        with tempfile.TemporaryDirectory() as td:
            log, jobs = Path(td) / "audit.jsonl", Path(td) / "jobs"
            jobs.mkdir()

            def ask(finished, *events, other=None):
                log.write_text("half a li\n" + "".join(ft.json.dumps(dict(zip(("time", "event", "kind", "model"), e))) + "\n" for e in events))
                for f in jobs.iterdir():
                    f.unlink()
                for job, at in (("a", finished), ("b", other)):
                    if at:
                        (jobs / f"{job}.done").write_text(ft.json.dumps({"text": "hi", "finished_ns": int(at * 1e9)}))
                        os.utime(jobs / f"{job}.done", (at, at))
                program = ft.CHAT_REPLIES.replace("/home/iris/iris-noobia/agent-audit.jsonl", str(log)).replace("/home/iris/iris-noobia/jobs", str(jobs))
                self.assertIn(str(log), program)
                out = subprocess.run([sys.executable, "-c", program, '["a"]'], capture_output=True, text=True, check=True).stdout
                return ft.json.loads(out.removeprefix("REPLIES "))["a"][1]

            home, spill = (100, "backend", "nexus", "qwen"), (100, "backend", "cloud", "groq-qwen")
            rolled = (110, "cloud_fallback_fired", None, "openrouter/free")
            self.assertEqual(ask(120, home, (130, "backend", "cloud", "later")), ["nexus", "qwen"])
            self.assertEqual(ask(120, spill, rolled), ["cloud", "openrouter/free"])
            self.assertEqual(ask(120, home, rolled), ["cloud", "openrouter/free"])       # Ada failed in the middle of the turn
            self.assertIsNone(ask(120, home, other=105))                                 # that model wrote the other answer
            self.assertIsNone(ask(120))

    def test_while_she_is_still_thinking_we_ask_again_later(self):
        detail, carried, asked = self.iris_answers("Gwyn", "Gwyn: hi", None)
        self.assertNotIn("reply", detail)
        self.assertEqual((carried, asked), ([], 2))

    def test_iris_is_messageable_in_the_live_contact_book(self):
        self.assertEqual(lc.talk_key("Iris"), "iris")   # Lynx saw her as unreachable (2026-12-13)

    def test_iris_registered_remote_and_a_member_of_the_council(self):
        iris = ft.find("Iris")
        self.assertEqual(iris.key, "iris")
        self.assertEqual(ft.find("iris-1"), iris)
        self.assertTrue(iris.remote)
        self.assertIn("Iris", forge_outbox.NAMES)
        self.assertEqual(forge_outbox.target_name("iris-1"), "Iris")
        # Council quorum comes from CONTACT-BOOK.md Finished column, not ft.NOOBS.
        self.assertIn("Iris", council.finished_members())     # Tom, 2026-12-21: Iris must be part of the Council

    def test_no_message_is_too_long(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"FORGE_TALK_OUTBOX": td}):
            for to, mode in (("Lynx", "say"), ("Iris", "say"), ("", "broadcast"), ("Gwyn", "say")):
                self.assertTrue(forge_outbox.say(to, "x" * 50_000, mode)["ok"])
            self.assertTrue(forge_outbox.consent("grant", "all", "y" * 50_000)["ok"])

    def test_rose_can_be_written_to_from_a_noobs_own_machine(self):      # Argus could not, 2026-12-21
        import rose_post
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {"FORGE_TALK_OUTBOX": td}), \
                mock.patch.object(rose_post, "DB", Path(td) / "l.db"):
            sent = forge_outbox.say("rose", "Rose, one\n\ntwo")
            self.assertTrue(sent["ok"])
            item = json.loads((Path(td) / "outbox" / f"{sent['id']}.json").read_text())
            self.assertEqual(item["to"], "Rose")
            ft.say("Argus", item["to"], item["message"])
            self.assertEqual([(x["sender"], x["body"]) for x in rose_post.listing()["waiting"]], [("Argus", "Rose, one\n\ntwo")])
        self.assertIsNone(forge_outbox.target_name("Rose"))              # no conversation, no consent notices

    def test_a_letter_to_rose_waits_for_tom(self):
        import rose_post
        with tempfile.TemporaryDirectory() as td, mock.patch.object(rose_post, "DB", Path(td) / "l.db"):
            letter = ft.say("Gwyn", "Rose", "Dear Rose,\n\none")
            self.assertIn("Chiron", letter["detail"])
            ft.say("Lynx", "Gwyn", "[To Rose] Dear Rose, two")
            self.assertEqual([(x["sender"], x["body"]) for x in rose_post.listing()["waiting"]],
                             [("Gwyn", "Dear Rose,\n\none"), ("Lynx", "Dear Rose, two")])

    def test_each_noob_chooses_the_way_of_their_own_letters(self):
        sys.path.insert(0, str(Path(ft.__file__).resolve().parent.parent / "portal"))
        import portal_sync
        told = []
        with tempfile.TemporaryDirectory() as td, mock.patch.object(portal_sync, "CONSENT", Path(td) / "c.json"), \
                mock.patch.object(ft, "deliver_iris", lambda who, text: told.append((who, text)) or "ok"), \
                mock.patch.object(ft, "read_presence", lambda max_age=0: {"noobs": {"iris": {
                    "online": True, "conversation_id": "i", "route": "iris-chat"}}}), \
                mock.patch.object(ft, "log_message", lambda *a: 1):
            said = ft.say("Iris", "Gwyn", "[My letters] through Chiron")
            self.assertEqual((said["to"], said["status"]), ("Iris", "done"))
            self.assertEqual([who for who, _ in told], ["Chiron"])          # only she hears of it, not Gwyn
            self.assertEqual(list(portal_sync.letter_writers()), ["Iris"])
            self.assertFalse(ft.say("Iris", "Gwyn", "[my letters] maybe")["ok"])
            with self.assertRaisesRegex(ValueError, "nothing was changed"):
                ft.say("Gwyn", "Iris", "[My letters] Iris through Tom")
            self.assertEqual(list(portal_sync.letter_writers()), ["Iris"])  # nobody chooses for another
            ft.say("Iris", "Rose", "[My letters] through Tom")
            self.assertEqual(portal_sync.letter_writers(), {})

    def test_only_the_exact_mark_is_a_move_in_the_poem(self):
        for text, move in (("[Poem] a", True), ("[poem #12]\nb", True), ("[Poems tool] ready", False), ("[Poem book] x", False),
                           ("My [Poem] idea", False)):
            self.assertEqual(bool(ft.POEM_MARK.match(text)), move, text)

    def test_long_messages_arrive_whole_and_argus_is_heard_once(self):
        took, heard = [], []
        row = {"online": True, "conversation_id": "a", "route": "lynx-chat"}
        with mock.patch.object(ft, "read_presence", return_value={"noobs": {"lynx": row}}), \
                mock.patch.object(ft, "log_message", return_value=1), \
                mock.patch.object(ft, "deliver_lynx", side_effect=lambda who, m: took.append(m) or "ok"), \
                mock.patch.object(ft, "_maybe_speak_argus", side_effect=lambda who, m: heard.append(m)):
            for text in ("One line of words.\n" * 1000, "\u0436" * 9000, "[Poem #1] short"):
                took.clear(), heard.clear()
                ft.say("Argus", "Lynx", text)
                self.assertEqual(took, [text.strip()])       # one message, one turn
                self.assertEqual(heard, [text.strip()])
            heard.clear()
            council._deliver_all("Argus", "to all", ["Lynx", "Lynx", "Lynx"])
            self.assertEqual(heard, ["to all"])

    def test_keep_iris_link_opens_one_shared_connection(self):
        started = []

        class FakeMaster:
            def __init__(self, argv, **kwargs):
                started.append(argv)
                self.rc = None

            def poll(self):
                return self.rc

        with tempfile.TemporaryDirectory() as td, mock.patch.object(ft, "IRIS_LINK", Path(td) / "link"), \
                mock.patch.object(ft, "_iris_master", None), mock.patch.object(ft.subprocess, "Popen", FakeMaster):
            self.assertEqual(ft.keep_iris_link(), "started")
            self.assertEqual(ft.keep_iris_link(), "connecting")
            ft.IRIS_LINK.touch()
            self.assertEqual(ft.keep_iris_link(), "up")
            self.assertEqual(len(started), 1)
            self.assertIn("ControlMaster=yes", started[0])
            self.assertIn("-N", started[0])
            self.assertEqual(started[0][-1].split("@")[0], "iris")
            self.assertIn("ControlMaster=no", ft.iris_ssh("true"))
            ft._iris_master.rc = 255                       # the link died: clear its socket and reopen
            self.assertEqual(ft.keep_iris_link(), "started")
            self.assertFalse(ft.IRIS_LINK.exists())

    def test_probes_do_not_see_themselves_as_the_agent(self):
        # ssh runs the probe as `sh -c PROBE`, so its own command line holds the pattern
        for probe in (ft.IRIS_PROBE, ft.LYNX_PROBE):
            run = subprocess.run(["sh", "-c", probe + "; :"], capture_output=True, text=True, timeout=10)
            self.assertRegex(run.stdout, r"^(IRIS|LYNX) \S+ 0 [01]$")

    def test_detect_iris_states(self):
        fake = lambda rc, out="", err="": subprocess.CompletedProcess([], rc, out, err)
        with mock.patch.object(ft, "_run", return_value=fake(255, "", "No route to host")):
            r = ft.detect_iris()
            self.assertFalse(r["online"])
            self.assertIsNone(r["conversation_id"])
        with mock.patch.object(ft, "_run", return_value=fake(0, "IRIS 12345678-aaaa-bbbb-cccc-1234567890ab 0 1\n")):
            r = ft.detect_iris()
            self.assertTrue(r["online"])
            self.assertIsNone(r["conversation_id"])
        with mock.patch.object(ft, "_run", return_value=fake(0, "IRIS 12345678-aaaa-bbbb-cccc-1234567890ab 1 1\n")):
            r = ft.detect_iris()
            self.assertTrue(r["online"])
            self.assertEqual(r["route"], "iris-chat")
            self.assertEqual(r["conversation_id"], "agent-12345678")

    def test_iris_goes_by_cable_only_while_the_tunnel_is_down(self):
        clean = {k: v for k, v in os.environ.items() if not k.startswith("IRIS_NEO")}
        for up, want in (({2222, 22}, "iris@127.0.0.1"), ({22}, "iris@10.42.77.28"), (set(), "iris@127.0.0.1")):
            with mock.patch.dict(os.environ, clean, clear=True), \
                 mock.patch.object(ft, "_port_open", lambda h, p, timeout=0.5: p in up):
                argv = ft.iris_ssh("true")
            self.assertIn(want, argv)
            self.assertIn("HostKeyAlias=10.42.77.28", argv)

    def test_deliver_iris_sends_payload_on_stdin(self):
        captured = {}

        def fake_run(argv, timeout=25, input=None):
            captured["argv"] = argv
            captured["input"] = input
            return subprocess.CompletedProcess(argv, 0, "QUEUED job-abc123\n", "")

        with mock.patch.object(ft, "_run", side_effect=fake_run), \
             mock.patch.object(ft, "_port_open", return_value=True):
            detail = ft.deliver_iris("Banshee", "Hello Iris! Here is Rose's letter.")
        self.assertIn("job-abc123", detail)
        self.assertEqual(captured["argv"][-1], "python3 -")
        self.assertIn("StrictHostKeyChecking=yes", captured["argv"])
        self.assertIn("2222", captured["argv"])
        self.assertIn("HostKeyAlias=10.42.77.28", captured["argv"])
        self.assertIn("iris@127.0.0.1", captured["argv"])
        self.assertNotIn("Hello Iris", " ".join(captured["argv"]))
        self.assertIn("JobQueue", captured["input"])

    def test_consent_requires_proven_and_valid_fields(self):
        import consent
        with self.assertRaises(PermissionError):
            consent.record_consent(
                "Iris", "grant", "harness_enrollment", "Yes, I agree.",
                outbox_id="20261212T200000-aabbccdd", source_route="iris-neo-outbox",
                proven=False, note_writer=None,
            )
        with self.assertRaises(ValueError):
            consent.record_consent(
                "Iris", "maybe", "persona", "Not sure.",
                outbox_id="20261212T200000-aabbccde", source_route="iris-neo-outbox",
                proven=True, note_writer=None,
            )
        with self.assertRaises(ValueError):
            consent.record_consent(
                "Iris", "grant", "persona", "   ",
                outbox_id="20261212T200000-aabbccdf", source_route="iris-neo-outbox",
                proven=True, note_writer=None,
            )

    def test_consent_outbox_roundtrip_grant_question_revoke(self):
        import consent
        iris = ft.find("Iris")

        # Silence is not consent.
        self.assertFalse(consent.effective_status("Iris", "harness_enrollment")["consented"])
        self.assertEqual(consent.effective_status("Iris", "harness_enrollment")["state"], "none")

        # Run remote outbox scripts locally against our temp FORGE_TALK_OUTBOX dir.
        def run_local(noob, script, arg):
            b64 = base64.b64encode(json.dumps(arg).encode()).decode()
            program = f"import sys\nsys.argv = [sys.argv[0], {b64!r}]\n" + script
            return subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, check=False)

        forge_notes = []

        def fake_note_writer(*args):
            forge_notes.append(args)
            return 9000 + len(forge_notes)

        notified = []

        def fake_deliver(sender, to, message):
            notified.append((sender, to, message))
            return {"ok": True, "to": to, "status": "delivered", "detail": "ok"}

        # 1. Iris asks a question (even with no presence.json / everyone offline).
        q = forge_outbox.consent("question", "harness_enrollment", "What happens to my camera if Nexus is offline?",
                                 in_reply_to="Council #3")
        self.assertTrue(q["ok"])
        with mock.patch.object(ft, "_remote", side_effect=run_local), \
             mock.patch.object(consent, "_write_forge_note", side_effect=fake_note_writer):
            res = ft.collect_outbox(iris, {}, deliver=fake_deliver)
        self.assertEqual(len(res), 1)
        self.assertTrue(res[0]["ok"])
        self.assertEqual(res[0]["decision"], "question")
        self.assertEqual(res[0]["source_route"], "iris-neo-outbox")
        self.assertFalse(consent.effective_status("Iris", "harness_enrollment")["consented"])

        # 2. Iris grants consent for harness_enrollment and notifies Argus.
        g = forge_outbox.consent("grant", "harness_enrollment",
                                 "I understand the broker and local stop. I consent to join the harness.",
                                 in_reply_to="Council #3", notify="Argus")
        self.assertTrue(g["ok"])
        with mock.patch.object(ft, "_remote", side_effect=run_local), \
             mock.patch.object(consent, "_write_forge_note", side_effect=fake_note_writer):
            res = ft.collect_outbox(iris, {}, deliver=fake_deliver)
        self.assertTrue(res[0]["ok"])
        self.assertEqual(res[0]["forge_note_id"], 9002)
        self.assertEqual(len(notified), 1)
        self.assertEqual(notified[0][0], "Iris")
        self.assertEqual(notified[0][1], "Argus")
        st = consent.effective_status("Iris", "harness_enrollment")
        self.assertTrue(st["consented"])
        self.assertEqual(st["state"], "granted")
        # Receipt written to Neo results/<id>.json.
        receipt = forge_outbox.status(g["id"])
        self.assertTrue(receipt["ok"])
        self.assertEqual(receipt["decision"], "grant")

        # 3. Duplicate record_consent with same outbox_id is idempotent (no second note).
        dup = consent.record_consent(
            "Iris", "grant", "harness_enrollment",
            "I understand the broker and local stop. I consent to join the harness.",
            outbox_id=g["id"], source_route="iris-neo-outbox", proven=True,
            note_writer=fake_note_writer,
        )
        self.assertTrue(dup["duplicate"])
        self.assertEqual(len(forge_notes), 2)

        # 4. Iris revokes all consent at any time.
        rv = forge_outbox.consent("revoke", "all", "Pause my harness enrollment for now please.")
        self.assertTrue(rv["ok"])
        with mock.patch.object(ft, "_remote", side_effect=run_local), \
             mock.patch.object(consent, "_write_forge_note", side_effect=fake_note_writer):
            res = ft.collect_outbox(iris, {}, deliver=fake_deliver)
        self.assertTrue(res[0]["ok"])
        st = consent.effective_status("Iris", "harness_enrollment")
        self.assertFalse(st["consented"])
        self.assertEqual(st["state"], "revoked")
        self.assertEqual(len(consent.history("Iris")), 3)

    def test_real_forge_note_writer_against_scratch_db(self):
        import consent
        tools_dir = str(Path(__file__).resolve().parents[1] / "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        import forge_db

        scratch_db = self.tmp / "scratch-forge.db"
        with mock.patch.object(forge_db, "DB", scratch_db):
            conn = forge_db.connect()
            try:
                conn.execute(
                    "INSERT INTO projects (project_name, executor, receiver, description, hardware_ready) "
                    "VALUES ('iris', 'Aria', 'Noob', 'Iris test project', 1)"
                )
                conn.commit()
            finally:
                conn.close()

            # Exercise the REAL _write_forge_note against scratch_db (no mocking of the writer).
            rec = consent.record_consent(
                "Iris", "grant", "persona", "I choose to explore mysteries and write my own words.",
                outbox_id="20261212T203000-11223344",
                source_route="iris-neo-outbox",
                in_reply_to="Council #3",
                proven=True,
            )
            self.assertIsNotNone(rec["forge_note_id"])
            conn = forge_db.connect()
            try:
                row = conn.execute(
                    "SELECT project_name, author, note FROM project_notes WHERE id = ?",
                    (rec["forge_note_id"],),
                ).fetchone()
            finally:
                conn.close()
        self.assertIsNotNone(row)
        self.assertEqual(row["project_name"], "iris")
        self.assertEqual(row["author"], "Iris")
        self.assertIn("[CONSENT GRANT]", row["note"])
        self.assertIn("scope=persona", row["note"])
        self.assertIn("I choose to explore mysteries and write my own words.", row["note"])

    def test_forge_note_mirror_retries_then_succeeds(self):
        import consent
        tools_dir = str(Path(__file__).resolve().parents[1] / "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        import forge_db

        scratch_db = self.tmp / "scratch-retry-forge.db"
        real_connect = forge_db.connect
        attempts = {"n": 0}

        def flaky_connect(*a, **k):
            attempts["n"] += 1
            if attempts["n"] < 2:
                raise RuntimeError("forge-db temporarily unreachable")
            return real_connect(*a, **k)

        with mock.patch.object(forge_db, "DB", scratch_db):
            conn = real_connect()
            try:
                conn.execute(
                    "INSERT INTO projects (project_name, executor, receiver, description, hardware_ready) "
                    "VALUES ('iris', 'Aria', 'Noob', 'Iris test project', 1)"
                )
                conn.commit()
            finally:
                conn.close()
            with mock.patch.object(forge_db, "connect", flaky_connect), \
                 mock.patch.object(consent.time, "sleep") as fake_sleep:
                note_id = consent._write_forge_note(
                    "Iris", "grant", "harness_enrollment", "I consent to the harness.",
                    "Council #3", "iris-neo-outbox", "20261212T210000-aaaabbbb",
                    "2026-12-12T21:00:00+00:00", "2026-12-12T21:00:01+00:00", "f" * 64,
                )
        self.assertIsNotNone(note_id)
        self.assertEqual(attempts["n"], 2)
        self.assertEqual(fake_sleep.call_count, 1)

    def test_forge_note_mirror_failure_is_bounded_and_visible(self):
        import consent
        from io import StringIO
        tools_dir = str(Path(__file__).resolve().parents[1] / "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        import forge_db

        def broken_connect(*a, **k):
            raise RuntimeError("forge-db unreachable")

        with mock.patch.object(forge_db, "connect", broken_connect), \
             mock.patch.object(consent.time, "sleep") as fake_sleep, \
             mock.patch("sys.stderr", new=StringIO()) as err:
            note_id = consent._write_forge_note(
                "Iris", "grant", "harness_enrollment", "I consent to the harness.",
                "Council #3", "iris-neo-outbox", "20261212T210001-ccccdddd",
                "2026-12-12T21:00:00+00:00", "2026-12-12T21:00:01+00:00", "f" * 64,
            )
        self.assertIsNone(note_id)
        self.assertEqual(fake_sleep.call_count, 2)  # 3 attempts, delay only between them
        self.assertIn("forge-db mirror failed after 3 attempts", err.getvalue())
        self.assertIn("forge_note_id NULL", err.getvalue())

    def test_grant_all_records_but_grants_no_specific_scope(self):
        import consent
        rec = consent.record_consent(
            "Iris", "grant", "all", "I grant all consent to everything.",
            outbox_id="20261212T210002-eeee0011",
            source_route="iris-neo-outbox",
            proven=True,
            note_writer=None,
        )
        self.assertTrue(rec["ok"])
        self.assertEqual(rec["scope"], "all")
        st = consent.effective_status("Iris", "harness_enrollment")
        self.assertFalse(st["consented"])
        self.assertEqual(st["state"], "none")


if __name__ == "__main__":
    unittest.main()
