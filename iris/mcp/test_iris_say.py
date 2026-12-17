"""iris_say: sentence pipeline (Rose-style), with a fake voice service and a fake player."""

import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import iris_tools as it  # noqa: E402


class FakeVoice(BaseHTTPRequestHandler):
    active = 0
    peak = 0
    lock = threading.Lock()

    def do_POST(self):  # noqa: N802
        text = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["text"]
        with FakeVoice.lock:
            FakeVoice.active += 1
            FakeVoice.peak = max(FakeVoice.peak, FakeVoice.active)
        time.sleep(0.3)
        with FakeVoice.lock:
            FakeVoice.active -= 1
        body = ("[" + text + "]").encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class IrisSayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        tmp = Path(self.tmp.name)
        self.out = tmp / "played.txt"
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeVoice)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        FakeVoice.peak = 0
        self.saved = (it.VOICE_URL, it.APLAY, it.SAY_LOCK, it.VOICE_FILE)
        it.VOICE_URL = f"http://127.0.0.1:{self.server.server_port}/say"
        it.APLAY = ["sh", "-c", f"cat >> '{self.out}'; sleep 0.2"]     # a slow speaker
        it.SAY_LOCK = tmp / "say.lock"
        it.VOICE_FILE = tmp / "voice.json"
        self.addCleanup(self._restore)

    def _restore(self):
        it.VOICE_URL, it.APLAY, it.SAY_LOCK, it.VOICE_FILE = self.saved

    def _played(self, want, deadline=15):
        end = time.time() + deadline
        while time.time() < end:
            if self.out.exists() and self.out.read_text().count("[") >= want:
                with open(it.SAY_LOCK, "a") as fh:      # the speaker has let go of the lock
                    import fcntl
                    fcntl.flock(fh, fcntl.LOCK_EX)
                return self.out.read_text()
            time.sleep(0.05)
        self.fail("not all sentences were played: " + (self.out.read_text() if self.out.exists() else ""))

    def test_sentences_split_fold_and_wrap(self):
        self.assertEqual(it._sentences("Hi. I am Iris, and I watch this room! Do you hear me?"),
                         ["Hi. I am Iris, and I watch this room!", "Do you hear me?"])
        long = it._sentences("word " * 200)
        self.assertTrue(all(len(x) <= 301 for x in long) and len(long) > 1)

    def test_one_sentence_is_played_before_the_tool_returns(self):
        r = json.loads(it._say({"text": "Hello Tom."}))
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.out.read_text(), "[Hello Tom.]")
        self.assertNotIn("speaking", r)
        self.assertTrue(it.SAY_LOCK.exists())
        self.assertEqual(it.SAY_LOCK.read_text(), "")  # timestamp is the mtime; the lock stays bounded
        self.assertLess(time.time() - it.SAY_LOCK.stat().st_mtime, 2)

    def test_long_reply_plays_in_order_with_parallel_synthesis_in_the_background(self):
        text = " ".join(f"This is sentence number {i} of my reply." for i in range(1, 7))
        t0 = time.monotonic()
        r = json.loads(it._say({"text": text}))
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["sentences"], 6)
        self.assertLess(time.monotonic() - t0, 1.5)            # returned after sentence 1 was made
        played = self._played(6)
        self.assertEqual(played, "".join(f"[This is sentence number {i} of my reply.]" for i in range(1, 7)))
        self.assertGreaterEqual(FakeVoice.peak, 2)             # later sentences were made side by side

    def test_iris_voice_get_sample_and_set(self):
        self.assertEqual(json.loads(it._voice({}))["voice"]["voice"], "en_GB-alba-medium")
        r = json.loads(it._voice({"action": "sample", "pitch_cents": 0, "rate": 0.8}))
        self.assertTrue(r["ok"], r)
        self.assertFalse(it.VOICE_FILE.exists())                 # a sample keeps nothing
        self.assertEqual(self.out.read_text(), f"[{it.VOICE_SAMPLE}]")
        r = json.loads(it._voice({"action": "set", "pitch_cents": 0, "rate": 0.8}))
        self.assertTrue(r["ok"] and r["saved_as_my_voice"], r)
        self.assertEqual(json.loads(it._voice({"action": "get"}))["voice"],
                         {"voice": "en_GB-alba-medium", "pitch_cents": 0, "rate": 0.8})
        self.assertFalse(json.loads(it._voice({"action": "set"}))["ok"])      # nothing to set
        self.assertFalse(json.loads(it._voice({"action": "shout"}))["ok"])

    def test_dead_voice_service_is_reported(self):
        it.VOICE_URL = "http://127.0.0.1:9/say"
        r = json.loads(it._say({"text": "Hello. Again."}))
        self.assertFalse(r["ok"])
        self.assertIn("unreachable", r["error"])

    def test_too_long_text_is_refused(self):
        self.assertFalse(json.loads(it._say({"text": "x" * 20001}))["ok"])


if __name__ == "__main__":
    unittest.main()
