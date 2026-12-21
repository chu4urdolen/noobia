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
        for name, value in {"STATE": "s.json", "LOCK": "l", "OPEN": "o.json", "LOG": "log.jsonl", "HANDOFFS": "handoffs"}.items():
            patcher = patch.object(chat, name, data / value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.turns = []


class NewConversationTest(ChatFiles):
    def codex(self, *replies):
        replies = list(replies)

        def run(session, message):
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
