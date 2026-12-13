"""Tests for Noobia's unified parallel & pipelined TTS (nexus_voice + noobia-say)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from common.autonomy.services.voice import service as voice_svc
from common.voice.pipelined_tts import split_sentences, stream_pipelined_wavs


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
        raw = "> **Yes**, this is `en_US/norman_medium` — see [notes](https://example.com) and a\\b *really* clean!"
        cleaned = voice_svc.clean_for_speech(raw)
        self.assertNotIn("*", cleaned)
        self.assertNotIn("`", cleaned)
        self.assertNotIn("/", cleaned)
        self.assertNotIn("\\", cleaned)
        self.assertNotIn(">", cleaned)
        self.assertNotIn("https://", cleaned)
        self.assertIn("Yes, this is en US norman medium", cleaned)
        self.assertIn("notes", cleaned)

    def test_pipelined_stream_preserves_order(self) -> None:
        with mock.patch("common.voice.pipelined_tts.synthesize_sentence", side_effect=lambda s, **kw: s.encode()):
            out = list(stream_pipelined_wavs("First. Second. Third.", parallel=3, noob="iris"))
        self.assertEqual(out, [b"First.", b"Second.", b"Third."])


if __name__ == "__main__":
    unittest.main()
