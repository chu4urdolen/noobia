import io
import json
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from common.autonomy.senses import ear  # noqa: E402

HALF = ear.RATE // 2


def tone(hz, level):
    return (level * np.sin(2 * np.pi * hz * np.arange(HALF) / ear.RATE)).astype(np.float32)


class EarTest(unittest.TestCase):
    def setUp(self):
        self.ear, self.at = ear.Ear(), 1000.0
        self.play(tone(500, .002), 60)

    def play(self, audio, seconds, **more):
        news = []
        for _ in range(int(seconds * 2)):
            self.at += .5
            news += self.ear.block(audio, more.get('speech', False), self.at, more.get('own', False), more.get('where'))
        return news

    def test_a_steady_room_says_nothing(self):
        self.assertEqual(self.play(tone(500, .002), 600), [])

    def test_a_loud_sound_once_and_how_high(self):
        self.assertEqual(self.play(tone(100, .5), 1), [('loud', 'a loud, low sound')])
        self.play(tone(500, .002), 10)
        self.assertEqual(self.play(tone(100, .5), 1), [])               # not again within twenty seconds
        self.play(tone(500, .002), 20)
        self.assertEqual(self.play(tone(4000, .5), .5), [('loud', 'a loud, high sound')])

    def test_a_new_sound_that_goes_on_becomes_usual(self):
        self.assertEqual(self.play(tone(1000, .007), 1.5), [])
        self.assertEqual(self.play(tone(1000, .007), 900), [('new', 'a new, middle sound that goes on')])

    def test_a_very_faint_change_is_no_news(self):
        quiet = ear.Ear()
        self.assertEqual([quiet.block(tone(500, .00001 if i < 60 else .002), False, i / 2) for i in range(80)], [[]] * 80)

    def test_a_voice_and_the_quiet_after_it(self):
        self.play(tone(500, .002), 300)
        self.assertEqual(self.play(tone(300, .1), 12, speech=True), [('voice', 'a voice, after 6 minutes without one')])
        self.assertEqual(self.play(tone(500, .002), 200), [('quiet', 'that nobody has spoken for half a minute, after talking')])
        self.assertEqual(self.play(tone(300, .1), 5, speech=True), [('voice', 'a voice, after 3 minutes without one')])
        self.play(tone(500, .002), 40)
        self.assertEqual(self.play(tone(300, .1), 5, speech=True), [])          # the talk goes on, that is no news

    def test_my_own_voice_is_no_news(self):
        self.assertEqual(self.play(tone(300, .5), 60, own=True, speech=True), [])
        self.assertEqual(self.play(tone(100, .5), .5), [('loud', 'a loud, low sound')])      # and it is not what is usual

    def test_five_minutes_are_kept_and_a_piece_is_given(self):
        self.play(tone(500, .002), 400, where=90)
        self.assertLessEqual(len(self.ear.kept), ear.KEEP_S * 2 + 1)
        self.play(tone(100, .5), 1, where=149, own=True)
        began, pcm, where, own = self.ear.piece(self.at - 2, self.at)
        self.assertEqual((began, len(pcm), where, own), (self.at - 2, 4 * ear.RATE, [90, 90, 149, 149], 1.0))
        self.assertIsNone(self.ear.piece(self.at - 1000, self.at - 900))
        self.ear.forget()
        self.assertIsNone(self.ear.piece(0, self.at))

    def test_auris_tells_the_sounds_and_never_the_words(self):
        report = {'events': {'all_sounds': [{'label': 'Ding', 'score': .62}]}, 'transcript': {'text': 'a secret'}, 'text_report': 'a secret',
                  'sound': {'character': ['tonal'], 'onsets': {'count': 1, 'times_s': [.5]}, 'tones_and_hum': {'dominant_pitch_hz': 1320.0},
                            'loudness_envelope': {'points': [{'rms_dbfs': -20.4}]}}}
        asked = []

        def opener(request, timeout):
            asked.append(request.data)
            return io.BytesIO(json.dumps(report).encode())
        heard = ear.listen(b'\0\0' * 100, opener=opener)
        self.assertEqual((heard['kinds_of_sound'], heard['how_many_beginnings'], heard['clearest_tone_hz']), ({'Ding': .62}, 1, 1320.0))
        self.assertNotIn('secret', json.dumps(heard))
        self.assertTrue(asked[0].startswith(b'RIFF'))


if __name__ == '__main__':
    unittest.main()
