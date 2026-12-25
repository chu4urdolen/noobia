import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'chatbot'), str(HERE.parents[1] / 'common/autonomy')]
import ranker
import rose_eye
import sense
import tool_dispatch


class RoseEyeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name)
        self.stop, self.shown = home / 'eye.disable', []
        outer = self

        class Sign:
            works = True

            def __call__(self, on):
                outer.shown.append(on)
                return on and self.works
        self.sign = Sign
        for name, value in dict(CHOICE=home / 'eye.json', STOP=self.stop, LOCK=home / 'lock', Sign=Sign).items():
            patch = mock.patch.object(rose_eye, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(rose_eye.subprocess, 'run', return_value=mock.Mock(returncode=0, stdout=b'\xff\xd8x'))
        self.run_ = patch.start()
        self.addCleanup(patch.stop)

    def test_open_show_close(self):
        self.assertEqual(rose_eye.handle({'action': 'show'}, '')['eye'], 'closed')
        opened = rose_eye.handle({'action': 'open', 'minutes': 20, 'every_minutes': None}, '')
        self.assertEqual((opened['eye'], opened['minutes_left'], opened['a_look_every_minutes']), ('open', 20, 1))
        self.assertEqual(rose_eye.handle({'action': 'close'}, '')['eye'], 'closed')

    def test_a_stand_in_only_shows_and_closes(self):
        for action in ('open', 'look'):
            with self.assertRaisesRegex(ValueError, 'stand-in'):
                rose_eye.handle({'action': action}, 'gpt')
        rose_eye.handle({'action': 'close'}, 'gpt')
        self.assertEqual(self.shown, [])

    def test_switched_off_in_the_house(self):
        rose_eye.handle({'action': 'open'}, '')
        self.stop.touch()
        for action in ('open', 'look'):
            with self.assertRaisesRegex(ValueError, 'Ask Tom'):
                rose_eye.handle({'action': action}, '')
        self.assertIn('switched it off', rose_eye.handle({'action': 'show'}, '')['eye'])

    def test_one_look_with_the_sign_before_and_dark_after(self):
        with mock.patch.object(rose_eye, 'describe', return_value={'things': ['vase'], 'in_words': 'a vase'}):
            self.assertEqual(rose_eye.handle({'action': 'look'}, '')['seen']['things'], ['vase'])
        self.assertEqual(self.shown, [True, False])
        self.sign.works = False
        self.run_.reset_mock()
        with self.assertRaisesRegex(ValueError, 'No look'):
            rose_eye.handle({'action': 'look'}, '')
        self.run_.assert_not_called()

    def test_a_failed_camera_says_why(self):
        self.run_.return_value = mock.Mock(returncode=255, stdout=b'', stderr=b'one\nERROR: no cameras available\n')
        with self.assertRaisesRegex(RuntimeError, 'no cameras available'):
            rose_eye.look()

    def test_old_camera_tools_keep_the_same_rules(self):
        home = Path(self.stop.parent)
        (home / '.config/rose-chat').mkdir(parents=True)
        with mock.patch.object(tool_dispatch.Path, 'home', return_value=home), \
                mock.patch.dict(os.environ, XDG_RUNTIME_DIR=str(home), ROSE_STAND_IN=''), \
                mock.patch.object(tool_dispatch.subprocess, 'call', return_value=0) as call, mock.patch('builtins.print'):
            self.assertEqual(tool_dispatch.dispatch('rose_camera_snapshot', {}), 0)
            (home / '.config/rose-chat/eye.disable').touch()
            self.assertEqual(tool_dispatch.dispatch('rose_camera_snapshot', {}), 1)
            (home / '.config/rose-chat/eye.disable').unlink()
            with mock.patch.dict(os.environ, ROSE_STAND_IN='gpt'):
                self.assertEqual(tool_dispatch.dispatch('rose_camera_snapshot', {}), 1)
        call.assert_called_once()

    def test_the_line_becomes_a_sentence(self):
        patterns = {p['id']: p for p in json.loads((HERE / 'patterns.json').read_text())['store']}
        line = sense.parse_line(sense.format_line(1, 'camera', 'objects.seen', {'cam': 'syra', 'n': 2}, 'potted_plant(0.91)/person(0.80)'))
        self.assertEqual(ranker.fill_template(patterns['rose-eye-seen'], line), ('Your open eye sees: potted plant, person.', True))
        for name in ('rose-eye-seen', 'rose-eye-rests'):
            ranker.validate_pattern(patterns[name], [])


if __name__ == '__main__':
    unittest.main()
