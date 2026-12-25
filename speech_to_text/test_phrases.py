"""Speech is parted at pauses and breaths, never inside a word, and nothing is lost."""
import json
import pathlib
import socket
import tempfile
import unittest
from unittest import mock

import numpy as np

import live

R = live.RATE


def spans(audio, options):
    """A stand-in for the voice detector: loud is speech. Silences shorter than the options ask for do not count."""
    gap = options.min_silence_duration_ms * R // 1000
    loud = np.flatnonzero(np.abs(audio) > .1)
    if not len(loud):
        return []
    breaks = np.flatnonzero(np.diff(loud) > gap)
    return [{'start': int(a), 'end': int(b) + 1} for a, b in zip(loud[np.r_[0, breaks + 1]], loud[np.r_[breaks, -1]])]


def talk(*pieces):
    """(seconds, loud) pieces, padded to whole half-second blocks."""
    audio = np.concatenate([np.full(int(s * R), .5 if loud else 0, np.float32) for s, loud in pieces])
    audio = np.pad(audio, (0, -len(audio) % (R // 2)))
    return audio, [audio[i:i + R // 2] for i in range(0, len(audio), R // 2)]


class PhraseTests(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(live, 'get_speech_timestamps', spans)
        patch.start()
        self.addCleanup(patch.stop)

    def run_(self, blocks, **more):
        clock = iter(np.arange(.5, 10000, .5))
        return list(live.phrases(iter(blocks), 2, clock=lambda: next(clock), **more))

    def test_a_pause_ends_a_phrase(self):
        audio, blocks = talk((1, 0), (3, 1), (2, 0), (4, 1), (2, 0))
        got = self.run_(blocks)
        self.assertEqual([round(float((p > .1).sum()) / R, 1) for p, _, _ in got], [3, 4])
        self.assertEqual([last for _, _, last in got], [4, 10])

    def test_a_long_story_is_parted_only_in_a_breath(self):
        audio, blocks = talk(*[(7.3, 1), (.7, 0)] * 12)
        got = self.run_(blocks)
        self.assertGreater(len(got), 2)
        self.assertTrue(np.array_equal(np.concatenate([p for p, _, _ in got]), audio))       # every sample once, in order
        for piece, _, _ in got[:-1]:
            self.assertTrue((piece[-R // 10:] == 0).all())
        self.assertTrue(all((p[:R // 10] == 0).all() for p, _, _ in got[1:]))

    def test_a_short_breath_counts_only_after_a_minute(self):
        _, blocks = talk(*[(7.3, 1), (.4, 0)] * 12)
        got = self.run_(blocks)
        self.assertEqual(len(got), 2)
        self.assertGreaterEqual(len(got[0][0]), 50 * R)

    def test_without_any_breath_it_is_not_cut(self):
        _, blocks = talk((120, 1), (1.5, 0))
        self.assertEqual(len(self.run_(blocks)), 1)

    def test_endless_noise_does_not_fill_the_memory_and_loses_nothing(self):
        audio, blocks = talk((70, 1))
        got = self.run_(blocks, longest=30)
        self.assertEqual(len(np.concatenate([p for p, _, _ in got])), len(audio))
        self.assertTrue(all(len(p) <= 30 * R for p, _, _ in got))

    def test_the_last_words_are_kept_when_the_microphone_closes(self):
        _, blocks = talk((1, 0), (2, 1))
        self.assertEqual(len(self.run_(blocks)), 1)


class TeeTests(unittest.TestCase):
    def test_the_ear_gets_every_block_and_a_late_one_is_let_go(self):
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / 'ear.sock'
            path.touch()                                            # left behind by a machine that stopped at once
            tee = live.Tee(path)
            self.assertEqual(path.stat().st_mode & 0o777, 0o700)
            audio = np.full(R // 2, .5, np.float32)
            tee.send(audio, True)                                   # nobody listens
            with socket.socket(socket.AF_UNIX) as ear:
                ear.settimeout(2)
                ear.connect(str(path))
                tee.send(audio, True)
                with ear.makefile('rb') as stream:
                    head = json.loads(stream.readline())
                    sound = np.frombuffer(stream.read(head['bytes']), '<i2')
                    self.assertEqual((head['speech'], len(sound), int(sound[0])), (True, R // 2, 16383))
                    for _ in range(200):                            # it stops reading: the microphone does not wait for it
                        tee.send(audio, False)
                    self.assertIsNone(tee.listener)
            tee.server.close()
        live.Tee('/nonexistent/folder/ear.sock').send(audio, True)  # no ear is possible: the transcription goes on


if __name__ == '__main__':
    unittest.main()
