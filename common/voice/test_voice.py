"""Tests for Noobia's unified parallel & pipelined TTS (nexus_voice + noobia-say)."""
from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from common.autonomy.services.voice import service as voice_svc
from common.voice.pipelined_tts import speak_pipelined, split_sentences, stream_pipelined_wavs


class TestUnifiedTTS(unittest.TestCase):
    def test_sentence_splitting(self) -> None:
        text = "Iris reporting. All systems operational! Are we ready? Yes."
        parts = split_sentences(text)
        self.assertEqual(parts, [
            "Iris reporting.",
            "All systems operational!",
            "Are we ready?",
            "Yes.",
        ])

    def test_preserved_profiles_exist(self) -> None:
        self.assertEqual(voice_svc.NOOB_PROFILES["rose"]["voice"], "en_GB-cori-high")
        self.assertEqual(voice_svc.NOOB_PROFILES["lynx"]["voice"], "en_US-kristin-medium")
        self.assertEqual(voice_svc.NOOB_PROFILES["lynx"]["pitch_cents"], 500)
        self.assertAlmostEqual(voice_svc.NOOB_PROFILES["lynx"]["volume"], 0.20)
        self.assertEqual(voice_svc.NOOB_PROFILES["lynx"]["sample_rate"], 48000)
        self.assertEqual(voice_svc.NOOB_PROFILES["lynx"]["channels"], 2)
        self.assertEqual(voice_svc.NOOB_PROFILES["iris"]["voice"], "en_GB-alba-medium")
        self.assertEqual(voice_svc.NOOB_PROFILES["iris"]["pitch_cents"], 500)
        self.assertEqual(voice_svc.NOOB_PROFILES["argus"]["voice"], "en_US-norman-medium")
        self.assertEqual(voice_svc.NOOB_PROFILES["argus"]["pitch_cents"], -100)
        self.assertEqual(voice_svc.NOOB_PROFILES["argus"]["rate"], 0.88)
        self.assertEqual(voice_svc.NOOB_PROFILES["argus"]["reverb_mix"], 0.18)
        self.assertEqual(voice_svc.NOOB_PROFILES["banshee"]["voice"], "en_US-ljspeech-medium")
        self.assertEqual(voice_svc.NOOB_PROFILES["banshee"]["pitch_cents"], 360)
        self.assertEqual(voice_svc.NOOB_PROFILES["banshee"]["rate"], 1.55)

    def test_parse_applies_profile_defaults(self) -> None:
        req = voice_svc.parse(json.dumps({"noob": "lynx", "text": "Hello Lynx."}).encode("utf-8"))
        self.assertEqual(req["voice"], "en_US-kristin-medium")
        self.assertEqual(req["cents"], 500)
        self.assertAlmostEqual(req["volume"], 0.20)
        self.assertEqual(req["sample_rate"], 48000)
        self.assertEqual(req["channels"], 2)

        argus = voice_svc.parse(json.dumps({"noob": "argus", "text": "I keep the record."}).encode("utf-8"))
        self.assertEqual((argus["voice"], argus["cents"], argus["rate"], argus["reverb_mix"]),
                         ("en_US-norman-medium", -100, 0.88, 0.18))
        banshee = voice_svc.parse(json.dumps({"noob": "banshee", "text": "I have an idea!"}).encode("utf-8"))
        self.assertEqual((banshee["voice"], banshee["cents"], banshee["rate"], banshee["reverb_mix"]),
                         ("en_US-ljspeech-medium", 360, 1.55, 0.0))

    def test_clean_for_speech_strips_markdown_and_slashes(self) -> None:
        raw = "> **Yes**, this is `en_US/norman-medium` — see [notes](https://example.com) and a\\b *really* clean!"
        cleaned = voice_svc.clean_for_speech(raw)
        for ch in ("*", "`", "/", "\\", "-", "—", ">"):
            self.assertNotIn(ch, cleaned)
        self.assertNotIn("https://", cleaned)
        self.assertIn("Yes, this is en US norman medium see notes and a b really clean!", cleaned)

    def test_every_sox_runs_on_one_thread(self) -> None:
        """Many threads made Lynx's sentences miss her 8 s limit, and she spoke with her spare voice."""
        calls = []

        def fake(cmd, **_kw):
            calls.append(cmd)
            for part in cmd:
                if part.endswith(".wav") and not Path(part).exists():
                    Path(part).write_bytes(b"x" * 200)

        with mock.patch.object(voice_svc.subprocess, "run", side_effect=fake):
            for noob in ("lynx", "argus"):
                voice_svc._synthesize_one("Hello.", {**voice_svc.NOOB_PROFILES[noob], "voice_path": "v.onnx",
                                                     "cents": voice_svc.NOOB_PROFILES[noob]["pitch_cents"],
                                                     "reverb_mix": voice_svc.NOOB_PROFILES[noob].get("reverb_mix", 0.0)})
        sox = [c for c in calls if c[0] == voice_svc.SOX]
        self.assertEqual(len(sox), 4)       # Lynx: pitch; Argus: pitch, reverb, mix
        self.assertTrue(all(c[1] == "--single-threaded" for c in sox))

    def test_pipelined_stream_preserves_order(self) -> None:
        with mock.patch("common.voice.pipelined_tts.synthesize_sentence", side_effect=lambda s, **kw: s.encode()):
            out = list(stream_pipelined_wavs("First. Second. Third.", parallel=3, noob="iris"))
        self.assertEqual(out, [b"First.", b"Second.", b"Third."])

    def test_concurrent_speak_pipelined_serializes_utterances(self) -> None:
        """Two concurrent speak_pipelined calls must never overlap their playback."""
        events: list[tuple[str, str]] = []
        ev_lock = threading.Lock()
        first_started = threading.Event()

        def fake_play(blob: bytes) -> None:
            tag = blob.decode("utf-8")
            with ev_lock:
                events.append(("start", tag))
            if tag == "A1.":
                first_started.set()
            time.sleep(0.08)
            with ev_lock:
                events.append(("end", tag))

        with tempfile.TemporaryDirectory() as tmp:
            lock_file = Path(tmp) / "noobia-say.lock"
            with mock.patch("common.voice.pipelined_tts.synthesize_sentence", side_effect=lambda s, **kw: s.encode()):
                t1 = threading.Thread(
                    target=speak_pipelined,
                    args=("A1. A2.",),
                    kwargs={"player": fake_play, "lock_path": lock_file, "noob": "argus"},
                )
                t2 = threading.Thread(
                    target=speak_pipelined,
                    args=("B1. B2.",),
                    kwargs={"player": fake_play, "lock_path": lock_file, "noob": "argus"},
                )
                t1.start()
                self.assertTrue(first_started.wait(timeout=2.0))
                t2.start()
                t1.join(timeout=5.0)
                t2.join(timeout=5.0)

        self.assertEqual(events, [
            ("start", "A1."), ("end", "A1."),
            ("start", "A2."), ("end", "A2."),
            ("start", "B1."), ("end", "B1."),
            ("start", "B2."), ("end", "B2."),
        ])


if __name__ == "__main__":
    unittest.main()
