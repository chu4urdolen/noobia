"""Argus's page chat: a new conversation keeps the old one, with his handoff, and starts fresh."""

import fcntl
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import argus_web_chat as chat

OLD, NEW = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"


class ChatFiles(unittest.TestCase):
    """Every chat file lives in a throwaway folder."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        data = Path(folder.name) / "data"
        for name, value in {"STATE": "s.json", "LOCK": "l", "OPEN": "o.json", "LOG": "log.jsonl",
                            "BOOT_STATE": "boot.json", "HANDOFFS": "handoffs"}.items():
            patcher = patch.object(chat, name, data / value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, val in (("clock_synced", lambda: True), ("absence_lines", lambda: [])):
            p = patch.object(chat, name, val)
            p.start()
            self.addCleanup(p.stop)
        self.turns = []


class NewConversationTest(ChatFiles):
    def codex(self, *replies):
        replies = list(replies)

        def run(session, message, limit_s=None):
            self.turns.append((session, message))
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return session or (NEW if len(self.turns) > 1 else OLD), reply
        return patch.object(chat, "run_turn", run)

    def test_close_and_start_fresh(self):
        with self.codex("Hello Tom", "# The second try\nUnfinished: none. See #918.", "Fresh"):
            chat.chat("Hello")
            closed = chat.new_conversation()
            self.assertEqual((closed["closed"], closed["title"], closed["handoff"]), (True, "The second try", True))
            self.assertEqual(chat.heartbeat(), {"open": False})
            self.assertFalse(chat.OPEN.exists())
            self.assertFalse(chat.new_conversation()["closed"])  # nothing to close, and no turn spent on it
            chat.chat("Again")
        self.assertEqual([s for s, _ in self.turns], [None, OLD, None])
        handoff = next(chat.HANDOFFS.glob("*.md"))
        self.assertIn(str(handoff), self.turns[2][1])            # he can read it if he wants ...
        self.assertNotIn("Unfinished", self.turns[2][1])         # ... but it is not pushed into the new chat
        self.assertEqual(handoff.stat().st_mode & 0o777, 0o600)
        rows = chat.history(0)["items"]
        self.assertEqual([r["n"] for r in rows], [1, 2, 3])
        self.assertEqual((rows[1]["event"], rows[1]["session_id"]), ("closed", OLD))
        self.assertEqual(rows[2]["text"], "Again")               # the page shows what was really written

    def test_closes_even_when_argus_cannot_answer(self):
        with self.codex("Hello", ValueError("out of tokens")):
            chat.chat("Hello")
            closed = chat.new_conversation()
        self.assertEqual((closed["closed"], closed["handoff"], closed["problem"]), (True, False, "out of tokens"))
        self.assertFalse(chat.STATE.exists())

    def test_never_interrupts_an_answer(self):
        with self.codex("Hello"):
            chat.chat("Hello")
            with chat.LOCK.open("a+") as other:
                fcntl.flock(other, fcntl.LOCK_EX)
                with self.assertRaisesRegex(ValueError, "still answering"):
                    chat.new_conversation()
        self.assertTrue(chat.STATE.exists())

    def test_boot_pack_runs_once_per_boot_id_and_keeps_old_on_failure(self):
        with self.codex("Hello", ValueError("Qwen busy"), "# Boot handoff\nAll clear.", "Fresh"):
            chat.chat("Hello")
            failed = chat.boot_pack("boot-1")
            self.assertEqual((failed["packed"], failed["kept_old"]), (False, True))
            self.assertEqual(chat.saved_session(), OLD)          # failed pack keeps old conversation
            ok = chat.boot_pack("boot-1")
            self.assertEqual((ok["packed"], ok["title"]), (True, "Boot handoff"))
            self.assertIsNone(chat.saved_session())
            again = chat.boot_pack("boot-1")
            self.assertEqual((again["packed"], again["already_handled"]), (False, True))
            chat.chat("You woke up")
        self.assertEqual([s for s, _ in self.turns], [None, OLD, OLD, None])

    def test_boot_pack_never_interrupts_and_honors_existing_handoff(self):
        with self.codex("Hello"):
            chat.chat("Hello")
            with chat.LOCK.open("a+") as other:
                fcntl.flock(other, fcntl.LOCK_EX)
                busy = chat.boot_pack("boot-2")
            self.assertEqual((busy["packed"], busy["busy"]), (False, True))
            self.assertEqual(chat.saved_session(), OLD)
            chat.HANDOFFS.mkdir(parents=True, exist_ok=True)
            own = chat.HANDOFFS / "self-written.md"
            own.write_text("My own handoff\nNothing pending.\n")
            packed = chat.boot_pack("boot-2")
            self.assertEqual((packed["packed"], packed["existing_handoff"], packed["title"]),
                             (True, True, "My own handoff"))
            self.assertIsNone(chat.saved_session())
            self.assertEqual(len(self.turns), 1)                 # did not generate a competing handoff

    def test_boot_pack_empty_handoff_is_failure_and_keeps_old(self):
        with self.codex("Hello", "   \n  "):
            chat.chat("Hello")
            res = chat.boot_pack("boot-empty")
            self.assertEqual((res["packed"], res["kept_old"]), (False, True))
            self.assertIn("empty", res["problem"])
            self.assertEqual(chat.saved_session(), OLD)

    def test_boot_pack_ignores_stale_mid_session_handoff_and_names_it(self):
        import os as _os
        with self.codex("Hello", "Later turn", "# Fresh handoff\nIncludes later work."):
            chat.chat("Hello")
            chat.HANDOFFS.mkdir(parents=True, exist_ok=True)
            mid = chat.HANDOFFS / "early.md"
            mid.write_text("Early handoff\nBefore later turns.\n")
            past = chat.LOG.stat().st_mtime - 7200
            _os.utime(mid, (past, past))
            chat.chat("Later")
            res = chat.boot_pack("boot-mid")
            self.assertEqual((res["packed"], res["title"]), (True, "Fresh handoff"))
            self.assertIn(str(mid), self.turns[-1][1])

    def test_long_handoff_is_kept_whole_without_truncation(self):
        long_text = "Long title\n" + ("Detailed record line. " * 600)
        self.assertGreater(len(long_text), 12000)
        with self.codex("Hello", long_text):
            chat.chat("Hello")
            res = chat.boot_pack("boot-long")
            self.assertTrue(res["packed"])
            self.assertEqual(Path(res["path"]).read_text().strip(), long_text.strip())
            self.assertEqual(chat.history(0)["items"][-1]["handoff"], long_text.strip())

    def test_failed_manual_handoff_warns_not_to_trust_stale_handoff_and_unchecked_clock(self):
        with self.codex("One", "First handoff\nDetails.", "Two", ValueError("offline"), "Three"):
            chat.chat("One")
            chat.new_conversation()
            chat.chat("Two")
            chat.new_conversation()                              # fails handoff, closes anyway
            with patch.object(chat, "clock_synced", return_value=False), \
                    patch.object(chat, "absence_lines", return_value=["NOOBIA P1 clock clock.boot dark_s=1200"]):
                chat.chat("Three")
        opening = self.turns[-1][1]
        self.assertIn("No handoff was written when the last conversation closed", opening)
        self.assertIn("may be old", opening)
        self.assertIn("clock not verified against the network", opening)
        self.assertIn("clock.boot dark_s=1200", opening)


class CutOffTurnTest(ChatFiles):
    """A turn that runs out of time is logged with his last words, never lost (2026-12-12, message 1555)."""

    def fake_codex(self, script):
        codex = Path(chat.LOG).parent.parent / "codex"
        codex.parent.mkdir(parents=True, exist_ok=True)
        codex.write_text("#!/bin/sh\n" + script)
        codex.chmod(0o700)
        for name, value in {"CODEX": codex, "TURN_LIMIT_S": 2}.items():
            patcher = patch.object(chat, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_cut_off_turn_keeps_his_words(self):
        self.fake_codex("cat > /dev/null\n"
                        "echo '{\"type\":\"thread.started\",\"thread_id\":\"%s\"}'\n"
                        "echo '{\"type\":\"item.completed\",\"item\":{\"type\":\"agent_message\",\"text\":\"Halfway there\"}}'\n"
                        "exec sleep 30\n" % OLD)
        answer = chat.chat("Hello")
        self.assertTrue(answer["cut_off"])
        self.assertTrue(answer["reply"].startswith("Halfway there"))
        self.assertIn("cut off after 0 minutes", answer["reply"])
        row = chat.history(0)["items"][-1]
        self.assertEqual((row["text"], row["cut_off"]), ("Hello", True))
        self.assertEqual(chat.saved_session(), OLD)

    def test_cut_off_before_any_message(self):
        self.fake_codex("cat > /dev/null\nexec sleep 30\n")
        answer = chat.chat("Hello")
        self.assertIn("had sent no message yet", answer["reply"])
        self.assertEqual(len(chat.history(0)["items"]), 1)

    def test_finished_turn_is_unchanged(self):
        self.fake_codex("cat > /dev/null\n"
                        "echo '{\"type\":\"thread.started\",\"thread_id\":\"%s\"}'\n"
                        "echo '{\"type\":\"item.completed\",\"item\":{\"type\":\"agent_message\",\"text\":\"Done\"}}'\n" % OLD)
        answer = chat.chat("Hello")
        self.assertEqual(answer, {"reply": "Done", "n": 1})


class WhereHeMayWrite(unittest.TestCase):
    def test_his_outbox_and_two_ledgers_and_nothing_else_of_the_archive(self):
        """His own choice (2026-12-21): never the roster (registry/) or the shared events/ from an autonomous turn."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("outbox", "archive/promises", "archive/events", "archive/registry"):
                (root / name).mkdir(parents=True)
            with patch.object(chat, "FORGE_TALK_STATE", root / "outbox"), \
                    patch.object(chat, "PROMISES", root / "archive/promises"), \
                    patch.object(chat, "SECURITY", root / "archive/security"):
                self.assertEqual(chat.writable()[1::2], [str(root / "outbox"), str(root / "archive/promises")])
                (root / "archive/security").mkdir()
                self.assertEqual(chat.writable()[1::2][2:], [str(root / "archive/security")])
        self.assertEqual({chat.PROMISES, chat.SECURITY}, {chat.NOOBIA / "archive/promises", chat.NOOBIA / "archive/security"})


if __name__ == "__main__":
    unittest.main()
