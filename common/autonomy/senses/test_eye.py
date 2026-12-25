import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from senses import eye


class Answer:
    def __init__(self, objects):
        self.body = json.dumps({'objects': objects}).encode()

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


class EyeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.choice, self.stop = self.dir / 'eye.json', self.dir / 'eye.disable'
        self.found, self.lines, self.sign, self.looks = {'cup': 0.9}, [], [], 0
        self.sign_works = True
        self.eye = eye.Eye(self.choice, self.look, self.show, lambda *line: self.lines.append(line), stops=[self.stop], detect=lambda _: dict(self.found))
        self.now = time.time()

    def look(self):
        self.looks += 1
        return b'jpeg'

    def show(self, on):
        self.sign.append(on)
        return on and self.sign_works

    def test_closed_until_opened_and_no_look_at_all(self):
        self.assertEqual(self.eye.step(self.now), 'closed')
        self.assertEqual((self.looks, self.sign), (0, [False]))

    def test_new_things_are_told_once_and_again_after_five_minutes(self):
        eye.choose(self.choice, 60)
        self.assertEqual(self.eye.step(self.now), 'looked')
        self.assertEqual(self.lines, [(1, 'camera', 'objects.seen', {'cam': 'eye', 'n': 1}, 'cup(0.90)')])
        self.assertEqual(self.eye.step(self.now + 30), 'waiting')
        self.eye.step(self.now + 60)
        self.assertEqual((self.looks, len(self.lines)), (2, 1))
        self.found = {'cup': 0.9, 'person': 0.8}
        self.eye.step(self.now + 120)
        self.assertEqual(self.lines[1][4], 'cup(0.90)/person(0.80)')
        self.found = {}
        self.eye.step(self.now + 180)
        self.found = {'cup': 0.9}
        self.eye.step(self.now + 180 + 300)
        self.assertEqual(len(self.lines), 3)

    def test_closes_by_time_by_stop_and_after_a_start(self):
        eye.choose(self.choice, 1)
        self.assertEqual(self.eye.step(self.now + 61), 'closed')
        eye.choose(self.choice, 10)
        self.stop.touch()
        self.assertEqual(self.eye.step(self.now), 'closed')
        self.stop.unlink()
        self.assertEqual(self.eye.step(self.now), 'looked')
        with mock.patch.object(eye, 'boot', lambda: 'another start'):
            self.assertEqual(self.eye.step(self.now + 60), 'closed')
        self.assertFalse(self.sign[-1])

    def test_a_broken_or_too_generous_choice_is_closed(self):
        for text in ('', '[]', '{"boot": 1}', json.dumps({'boot': eye.boot(), 'until': self.now + 9e6, 'every_s': 60}),
                     json.dumps({'boot': eye.boot(), 'until': self.now + 60, 'every_s': 5})):
            self.choice.write_text(text)
            self.assertEqual(self.eye.step(self.now), 'closed', text)
        self.assertEqual(self.looks, 0)

    def test_no_sign_no_look(self):
        eye.choose(self.choice, 60)
        self.sign_works = False
        for i in range(4):
            self.eye.step(self.now + i)
        self.assertEqual(self.looks, 0)
        self.assertEqual([line[2] for line in self.lines], ['unavailable'])

    def test_closed_while_looking_the_picture_is_not_used(self):
        eye.choose(self.choice, 60)
        self.eye.look = lambda: self.stop.touch() or b'jpeg'
        self.eye.detect = mock.Mock()
        self.assertEqual(self.eye.step(self.now), 'closed')
        self.eye.detect.assert_not_called()

    def test_camera_failures_rest_until_opened_again(self):
        eye.choose(self.choice, 60)
        good, self.eye.look = self.eye.look, mock.Mock(side_effect=RuntimeError('no camera'))
        for i in range(6):
            self.eye.step(self.now + 60 * i)
        self.assertEqual((self.eye.look.call_count, len(self.lines)), (3, 1))
        self.assertFalse(self.sign[-1])
        self.eye.look = good
        eye.choose(self.choice, 61)
        self.assertEqual(self.eye.step(self.now + 400), 'looked')

    def test_nexus_away_or_camera_busy_is_not_a_failure(self):
        eye.choose(self.choice, 60)
        self.eye.detect = mock.Mock(side_effect=OSError)
        for i in range(5):
            self.assertEqual(self.eye.step(self.now + 60 * i), 'nexus: OSError')
        self.eye.look = mock.Mock(side_effect=eye.Busy)
        self.assertEqual(self.eye.step(self.now + 300), 'busy')
        self.assertEqual(self.lines, [])

    def test_choose_limits(self):
        for minutes, every in ((-1, 1), (721, 1), (5, 0.5), (5, 61)):
            with self.assertRaises(ValueError):
                eye.choose(self.choice, minutes, every)
        eye.choose(self.choice, 5)
        eye.choose(self.choice, 0)
        self.assertFalse(self.choice.exists())

    def test_one_user_of_the_camera(self):
        with eye.only_one(self.dir / 'lock'):
            with self.assertRaises(eye.Busy):
                with eye.only_one(self.dir / 'lock', 0.3):
                    pass
        with eye.only_one(self.dir / 'lock'):
            pass

    def test_names(self):
        objects = [{'label': 'Potted plant', 'confidence': 0.7}, {'label': 'potted plant', 'confidence': 0.8}, {'label': 'cat', 'confidence': 0.3}]
        self.assertEqual(eye.names(b'x', opener=lambda *a, **k: Answer(objects)), {'potted_plant': 0.8})


if __name__ == '__main__':
    unittest.main()
