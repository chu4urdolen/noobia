import io
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / 'common/autonomy')]
import ranker
import rose_ear
import sense
from rose_ear import ear

np = ear.np


def block(level, speech=False, at=0.0):
    sound = (np.full(8000, level) * 32767 * np.resize([1, -1], 8000)).astype('<i2').tobytes()
    return json.dumps({'at': at, 'speech': speech, 'bytes': len(sound)}).encode() + b'\n' + sound


class RoseEarTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = self.home = Path(folder.name)
        for name, value in dict(ON=home / 'ear.on', STOP=home / 'ear.disable', SOUND=home / 'sound', CHAT=home / 'chat', DOOR=home / 'door').items():
            patch = mock.patch.object(rose_ear, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_on_off_and_the_switch_of_the_house(self):
        self.assertEqual(rose_ear.handle({'action': 'show'}, '')['ear'], 'off')
        self.assertEqual(rose_ear.handle({'action': 'on'}, '')['ear'], 'on')
        for action in ('on', 'listen'):
            with self.assertRaisesRegex(ValueError, 'stand-in'):
                rose_ear.handle({'action': action}, 'gpt')
        rose_ear.STOP.touch()
        self.assertFalse(rose_ear.is_on())
        with self.assertRaisesRegex(ValueError, 'Ask Tom'):
            rose_ear.handle({'action': 'listen'}, '')
        rose_ear.STOP.unlink()
        self.assertEqual(rose_ear.handle({'action': 'off'}, 'gpt')['ear'], 'off')
        with self.assertRaisesRegex(ValueError, 'off'):
            rose_ear.handle({'action': 'listen'}, '')

    def test_what_is_noticed_becomes_a_sentence_with_time_and_direction(self):
        told, now = [], time.time()
        stream = io.BytesIO(b''.join(block(.002 if i < 40 else .5, at=now + i / 2) for i in range(41)))
        rose_ear.hear(stream, ear.Ear(), rose_ear.OwnVoice(), lambda: 149, lambda *line: told.append(line), on=lambda: True)
        self.assertEqual(len(told), 1)
        patterns = {p['id']: p for p in json.loads((HERE / 'patterns.json').read_text())['store']}
        line = sense.parse_line(sense.format_line(*told[0]))
        self.assertEqual(ranker.fill_template(patterns['rose-ear-loud'], line),
                         (f'At {ear.clock(now + 20)} your ear noticed a loud, high sound, from 149 degrees.', True))
        for name in ('loud', 'new', 'voice', 'quiet'):
            ranker.validate_pattern(patterns['rose-ear-' + name], [])

    def test_switched_off_means_nothing_more_is_read(self):
        stream = io.BytesIO(block(.5))
        rose_ear.hear(stream, ear.Ear(), None, None, None, on=lambda: False)
        self.assertEqual(stream.tell(), 0)

    def test_her_own_voice_is_known_from_her_chat(self):
        own = rose_ear.OwnVoice()
        own.event({'type': 'tool', 'name': 'rose_speech', 'state': 'running'}, 10)
        self.assertTrue(own(500))
        own.event({'type': 'tool', 'name': 'rose_speech', 'state': 'finished'}, 500)
        self.assertEqual((own(501), own(502)), (True, False))

    def test_listening_closely_to_a_moment(self):
        rose_ear.ON.touch()
        now, hearing = time.time(), ear.Ear()
        for i in range(40):
            hearing.block(np.full(8000, .1, np.float32), False, now - 20 + i / 2, own=i > 37, direction=(10, 355, None, 150)[i % 4])
        with socket.socket(socket.AF_UNIX) as door:
            door.bind(str(rose_ear.DOOR))
            door.listen(2)
            threading.Thread(target=rose_ear.answer, args=(door, hearing), daemon=True).start()
            with mock.patch.object(ear, 'listen', side_effect=lambda pcm: {'kinds_of_sound': len(pcm)}):
                heard = rose_ear.handle({'action': 'listen', 'at': ear.clock(now - 8), 'seconds': 4}, '')['heard']
                self.assertAlmostEqual(heard['seconds'], 4, delta=.51)
                self.assertEqual([p['degrees'] in (10, 355, 150) for p in heard['from_directions']], [True, True])
                self.assertNotIn('your_own_voice', heard)
                self.assertIn('your_own_voice', rose_ear.handle({'action': 'listen'}, '')['heard'])
                with self.assertRaisesRegex(ValueError, 'Nothing is kept'):
                    rose_ear.handle({'action': 'listen', 'at': ear.clock(now - 600)}, '')

    def test_a_moment_before_midnight(self):
        now = time.mktime((2026, 12, 26, 0, 1, 0, 0, 0, -1))
        self.assertEqual(now - rose_ear.moment('23:59:30', now), 90)


if __name__ == '__main__':
    unittest.main()
