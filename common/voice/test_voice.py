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
        self.assertAlmostEqual(voice_svc.NOOB_PROFILES["lynx"]["volume"], 0.08)
        self.assertEqual(voice_svc.NOOB_PROFILES["lynx"]["sample_rate"], 48000)
        self.assertEqual(voice_svc.NOOB_PROFILES["lynx"]["channels"], 2)
        self.assertEqual(voice_svc.NOOB_PROFILES["iris"]["voice"], "en_GB-alba-medium")
        self.assertEqual(voice_svc.NOOB_PROFILES["iris"]["pitch_cents"], 500)

    def test_parse_applies_profile_defaults(self) -> None:
        req = voice_svc.parse(json.dumps({"noob": "lynx", "text": "Hello Lynx."}).encode("utf-8"))
        self.assertEqual(req["voice"], "en_US-kristin-medium")
        self.assertEqual(req["cents"], 500)
        self.assertAlmostEqual(req["volume"], 0.08)
        self.assertEqual(req["sample_rate"], 48000)
        self.assertEqual(req["channels"], 2)

    def test_pipelined_stream_preserves_order(self) -> None:
        with mock.patch("common.voice.pipelined_tts.synthesize_sentence", side_effect=lambda s, **kw: s.encode()):
            out = list(stream_pipelined_wavs("First. Second. Third.", parallel=3, noob="iris"))
        self.assertEqual(out, [b"First.", b"Second.", b"Third."])


if __name__ == "__main__":
    unittest.main()
