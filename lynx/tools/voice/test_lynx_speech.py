"""Lynx's voice without a speaker: long texts play on by themselves, one voice at a time, and can be stopped."""

import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPT = Path(__file__).resolve().parent / "lynx-speech"
FAKE = '''
import importlib.machinery, importlib.util, sys, time
from pathlib import Path
loader = importlib.machinery.SourceFileLoader("ls", {script!r})
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("ls", loader)); loader.exec_module(m)
d = Path({dir!r})
m.THOUGHT_FILE, m.KEY_FILE, m.SPEAKING_FILE = d / "thought", d / "nokey", d / "speaking"
m.POWER_MODE_FILE = d / "power-mode"
def ready():
    if (d / "hot").exists(): raise RuntimeError("power or thermal guard failed")
    return "boot"
m.ready = ready
m.mute = m.unmute = lambda: None
def synth(text, out):
    out.write_text(text); return True
m.synthesize_flite_safe = synth
real = m.subprocess.run
def run(args, **kw):
    if args[0] == "aplay":
        time.sleep({pause}); open(d / "heard", "a").write(Path(args[-1]).read_text() + "\\n"); return
    return real(args, **kw)
m.subprocess.run = run
sys.exit(m.main())
'''


class Speech(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.env = {**os.environ, "LYNX_SPEECH_LOCK": str(self.d / "lock"), "LYNX_SPEECH_STOP": str(self.d / "stop")}

    def call(self, text, *args, pause=0.02):
        code = FAKE.format(script=str(SCRIPT), dir=str(self.d), pause=pause)
        t = time.monotonic()
        out = subprocess.run([sys.executable, "-c", code, *args], input=json.dumps({"text": text}), text=True,
                             capture_output=True, timeout=30, env=self.env)
        return json.loads(out.stdout), time.monotonic() - t

    def heard(self):
        return (self.d / "heard").read_text().splitlines() if (self.d / "heard").exists() else []

    def wait(self, count, limit=20):
        end = time.monotonic() + limit
        while len(self.heard()) < count and time.monotonic() < end:
            time.sleep(0.05)
        return self.heard()

    def test_short_words_are_finished_before_it_returns(self):
        answer, _ = self.call("Hello. I am here.")
        self.assertTrue(answer["ok"])
        self.assertEqual(self.heard(), ["Hello.", "I am here."])

    def test_a_letter_plays_whole_and_in_order_after_it_returns(self):
        words = [f"This is sentence number {i} of a long letter." for i in range(60)]
        answer, took = self.call(" ".join(words), pause=0.05)
        self.assertIn("started", answer["speaking"])
        self.assertLess(took, 2.5)
        self.assertEqual(self.wait(60), words)

    def test_nothing_is_added_to_a_letter(self):
        self.call(" ".join(f"Long one, sentence number {i}, carries on." for i in range(10)), pause=0.1)
        self.wait(1)
        answer, _ = self.call("Short.")
        self.assertFalse(answer["ok"])
        self.assertIn("still reading", answer["error"])
        self.assertEqual(len(self.wait(10)), 10)
        time.sleep(0.5)
        self.assertTrue(self.call("Short.")[0]["ok"])              # afterwards it is said as usual
        self.assertEqual(self.heard()[-1], "Short.")

    def test_two_long_texts_follow_each_other(self):
        for name in ("First", "Second"):
            self.call(" ".join(f"{name} letter, sentence number {i}, carries on." for i in range(8)), pause=0.05)
            self.wait(1)
        self.assertEqual([x.split()[0] for x in self.wait(16)], ["First"] * 8 + ["Second"] * 8)

    def test_stop_and_heat_end_a_long_text(self):
        for how in ("stop", "hot"):
            with self.subTest(how):
                (self.d / "heard").unlink(missing_ok=True)
                self.call(" ".join(f"Sentence number {i} of a very long letter." for i in range(40)), pause=0.15)
                self.wait(2)
                self.call("", "--stop") if how == "stop" else (self.d / "hot").touch()
                time.sleep(2.5)
                count = len(self.heard())
                self.assertLess(count, 15)
                time.sleep(0.6)
                self.assertEqual(len(self.heard()), count)

    def test_guard_and_size_refuse_aloud(self):
        self.assertIn("Nothing was said", self.call("a " * 10001)[0]["error"])
        (self.d / "hot").touch()
        self.assertEqual(self.call("word " * 100)[0], {"ok": False, "error": "power or thermal guard failed"})
        self.assertEqual(self.heard(), [])

    def test_an_endless_sentence_is_cut_between_words(self):
        loader = importlib.machinery.SourceFileLoader("ls", str(SCRIPT))
        m = importlib.util.module_from_spec(importlib.util.spec_from_loader("ls", loader))
        loader.exec_module(m)
        text = "word " * 300
        parts = m.split_sentences(text)
        self.assertLessEqual(max(map(len, parts)), 320)
        self.assertEqual(" ".join(parts), text.strip())


if __name__ == "__main__":
    unittest.main()
