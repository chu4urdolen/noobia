"""share_lines: raw lines reach the other Noob whole, once, and never get lost (LNX-91)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import share_lines as sl  # noqa: E402


class Talk:
    def __init__(self):
        self.sent, self.answers, self.refuse = [], {}, False

    def say(self, to, message):
        if self.refuse:
            return {"ok": False, "error": "no open conversation"}
        self.sent.append((to, message))
        return {"ok": True, "id": f"m{len(self.sent)}"}

    def status(self, msg_id):
        return self.answers.get(msg_id, {"ok": False, "error": "no message"})


class ShareLines(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        self.log, self.talk = d / "security.jsonl", Talk()
        self.c = {"to": "Argus", "log": str(self.log), "state": str(d / "s/state.json"), "about": "My security lines.",
                  "urgent": ["security.integrity.changed"], "digest_s": 1000, "retry_s": 100}
        self.add("config.changed", "old")
        self.go(0)

    def add(self, event, text):
        raw = json.dumps({"event": event, "text": text}, ensure_ascii=False)
        with self.log.open("a", encoding="utf-8") as fh:
            fh.write(raw + "\n")
        return raw

    def go(self, now, **k):
        return sl.run(self.c, self.talk, now, "abcd1234", **k)

    def test_history_is_not_sent_and_the_rest_waits_for_the_digest(self):
        raw = self.add("config.changed", "x" * 5000)
        self.assertEqual(self.go(10)["result"], "waiting for the digest")
        self.assertEqual(self.go(1001)["result"], "sent")
        self.assertIn(f"{sl.line_id(raw.encode())} {raw}", self.talk.sent[0][1])       # whole, however long
        self.assertNotIn('"old"', self.talk.sent[0][1])

    def test_the_id_is_the_hash_of_the_raw_bytes(self):
        import hashlib
        raw = self.add("a.new.kind.of.event", "\u0439")
        self.assertEqual(self.go(10)["result"], "waiting for the digest")     # unknown names are not urgent
        self.go(1001)
        last = self.log.read_bytes().rstrip(b"\n").split(b"\n")[-1]
        self.assertIn(hashlib.sha256(last).hexdigest()[:12] + " " + raw, self.talk.sent[0][1])

    def test_urgent_goes_at_once_and_only_once(self):
        self.add("config.changed", "a")
        self.add("security.integrity.changed", "b")
        self.assertEqual(self.go(10)["result"], "sent")
        self.assertEqual(self.go(20)["result"], "waiting for the last message to arrive")
        self.talk.answers["m1"] = {"ok": True, "status": "delivered"}
        self.assertEqual(self.go(30)["result"], "nothing new")
        self.assertEqual(len(self.talk.sent), 1)

    def test_a_lost_message_is_sent_again_with_what_came_since(self):
        first = self.add("security.integrity.changed", "b")
        self.go(10)
        later = self.add("config.changed", "c")
        self.talk.answers["m1"] = {"ok": True, "status": "waiting"}
        self.assertEqual(self.go(500)["result"], "waiting for the last message to arrive")   # Nexus has it: no second copy
        self.talk.answers["m1"] = {"ok": False, "status": "failed", "detail": "too old"}
        got = self.go(600)
        self.assertEqual((got["result"], got["lines"], got["retry"]), ("sent", 2, "too old"))
        self.assertTrue(self.talk.sent[1][1].endswith(f"{sl.line_id(first.encode())} {first}\n{sl.line_id(later.encode())} {later}"))

    def test_refused_half_written_and_dry_run_move_nothing(self):
        self.add("security.integrity.changed", "b")
        with self.log.open("a") as fh:
            fh.write('{"event": "half')
        self.assertEqual(self.go(5, dry_run=True)["lines"], 1)
        self.talk.refuse = True
        self.assertEqual(self.go(10)["result"], "not sent, will try again")
        self.talk.refuse = False
        self.assertEqual(self.go(20)["lines"], 1)
        self.assertNotIn("half", self.talk.sent[0][1])


if __name__ == "__main__":
    unittest.main()
