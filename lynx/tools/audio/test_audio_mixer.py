#!/usr/bin/env python3
"""Unit tests for lynx_mixer.py and music_box.py."""

from __future__ import annotations

from array import array
import math
import unittest

from lynx.tools.audio import lynx_mixer as mixer
from lynx.tools.audio import music_box as mb


class TestAudioMixerAndMusicBox(unittest.TestCase):
    def test_semitone_scale_c5_is_zero(self):
        self.assertAlmostEqual(mb.semitone_to_hz(0), 523.2511, places=2)
        self.assertAlmostEqual(mb.semitone_to_hz(12), 1046.5023, places=2)
        self.assertAlmostEqual(mb.semitone_to_hz(-12), 261.6256, places=2)
        # 11 semitones above C5 is B5 (~987.77 Hz)
        self.assertAlmostEqual(mb.semitone_to_hz(11), 987.7666, places=2)

    def test_parse_pattern_unlimited_and_pauses(self):
        steps = mb.parse_pattern("1 2 . 3 -11 12 . 0")
        self.assertEqual(steps, [1, 2, None, 3, -11, 12, None, 0])
        long_pat = " ".join(str(i % 12) for i in range(250))
        self.assertEqual(len(mb.parse_pattern(long_pat)), 250)

    def test_render_step_pcm_and_pause(self):
        pause = mb.render_step_pcm(None, 0.1, "chime")
        self.assertEqual(len(pause), int(0.1 * 48000) * 4)
        self.assertEqual(pause, b"\x00" * len(pause))

        note = mb.render_step_pcm(0, 0.1, "chime")
        self.assertEqual(len(note), int(0.1 * 48000) * 4)
        samples = array("h")
        samples.frombytes(note)
        self.assertGreater(max(abs(v) for v in samples), 1000)

    def test_mixer_sums_and_clamps_two_streams(self):
        a = array("h", [10000] * mixer.SAMPLES_PER_CHUNK).tobytes()
        b = array("h", [25000] * mixer.SAMPLES_PER_CHUNK).tobytes()
        out = array("h")
        out.frombytes(mixer.mix_chunks([a, b]))
        self.assertEqual(out[0], 32767)  # clamped cleanly without wrap-around

        c = array("h", [1000] * mixer.SAMPLES_PER_CHUNK).tobytes()
        d = array("h", [2500] * mixer.SAMPLES_PER_CHUNK).tobytes()
        out2 = array("h")
        out2.frombytes(mixer.mix_chunks([c, d]))
        self.assertEqual(out2[0], 3500)

    def test_music_db_save_list_load_delete(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "music_box.db"
            s = mb.save_song("sunrise", 0.5, "chime", "0 4 7 12 . 7 4 0", increment_plays=True, db_path=db)
            self.assertEqual(s["name"], "sunrise")
            self.assertEqual(s["play_count"], 1)

            loaded = mb.load_song("sunrise", increment_plays=True, db_path=db)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["play_count"], 2)
            self.assertEqual(loaded["pattern"], "0 4 7 12 . 7 4 0")

            songs = mb.list_songs(db_path=db)
            self.assertEqual(len(songs), 1)
            self.assertEqual(songs[0]["name"], "sunrise")

            # Different melody under same name MUST NOT overwrite — auto-versions to "sunrise (2)"
            s2 = mb.save_song("sunrise", 0.5, "bell", "0 2 4 5 7", increment_plays=True, db_path=db)
            self.assertEqual(s2["name"], "sunrise (2)")
            self.assertEqual(len(mb.list_songs(db_path=db)), 2)
            # Original "sunrise" is completely untouched
            self.assertEqual(mb.load_song("sunrise", db_path=db)["pattern"], "0 4 7 12 . 7 4 0")
            # And "sunrise (2)" can be loaded by name
            self.assertEqual(mb.load_song("sunrise (2)", db_path=db)["pattern"], "0 2 4 5 7")

            self.assertTrue(mb.delete_song("sunrise", db_path=db))
            self.assertTrue(mb.delete_song("sunrise (2)", db_path=db))
            self.assertEqual(mb.list_songs(db_path=db), [])


if __name__ == "__main__":
    unittest.main()
