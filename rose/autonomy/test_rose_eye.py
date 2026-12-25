import io
import json
import os
import subprocess
from pathlib import Path
import sys
import tempfile
import time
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

    def test_she_can_see_that_nobody_uses_the_camera(self):
        self.assertEqual(rose_eye.handle({'action': 'show'}, '')['using_the_camera_now'], 'nobody')
        program = Path(self.stop.parent) / 'rpicam-still'
        program.write_text('#!/bin/sh\nread line\n')
        program.chmod(0o755)
        with subprocess.Popen([program], stdin=subprocess.PIPE) as running:
            time.sleep(.3)
            self.assertEqual(rose_eye.handle({'action': 'show'}, '')['using_the_camera_now'], ['rpicam-still'])
            running.communicate(b'\n')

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
        with mock.patch.object(rose_eye, 'describe', side_effect=lambda picture, at: (self.shown[-1], at)):
            self.assertEqual(rose_eye.handle({'action': 'look', 'at': 'the vase'}, '')['seen'], (False, 'the vase'))     # dark while it is described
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

    def test_the_chip_says_what_and_where(self):
        names = ['person', 'bicycle', '-', 'potted plant']
        boxes = [[0, 0, 0, 0], [0.0, 0.4, 0.8, 0.0], [1, 1, 1, 1], [0.3, 0.6, 1.0, 0.2]]        # ymin, xmin, ymax, xmax of four things
        report = {'CnnOutputTensor': [*sum(boxes, []), 0.9, 0.8, 0.7, 0.3, 0, 3, 2, 1, 4]}
        self.assertEqual(rose_eye.places(report, names), {'person_on_the_left': 0.9, 'potted_plant_in_the_middle': 0.8})
        for broken in ({'CnnOutputTensor': [1, 2, 3]}, {'CnnOutputTensor': [1]}):
            with self.assertRaises(ValueError):
                rose_eye.places(broken, names)

    def glance(self, script, still_open=lambda: True):
        """A camera made of shell: it gets the real arguments, so the test sees what would be asked of the real one."""
        fake = Path(self.stop.parent) / 'camera'
        fake.write_text('#!/bin/bash\necho "$@" > ' + str(fake) + '.asked\nwhile [ "$1" != --metadata ]; do shift; done\n' + script)
        fake.chmod(0o755)
        told = []
        chip = HERE.parent / 'camera/imx500_mobilenet_ssd.json'
        with mock.patch.object(rose_eye, 'CAMERA', [str(fake)]), mock.patch.object(rose_eye, 'CHIP', chip):
            glance = rose_eye.Glance(lambda *line: told.append(line), still_open)
            return glance, told, glance(), fake.with_name('camera.asked')

    def test_a_glance_keeps_no_picture_and_notices_the_light(self):
        glance, told, found, asked = self.glance("echo '{\"Lux\": 100, \"CnnOutputTensor\": [0, 0.7, 1, 1, 0.8, 0, 1]}' > $2\n")
        self.assertEqual(found, {'person_on_the_right': 0.8})
        self.assertIn('--output /dev/null', asked.read_text())
        self.assertEqual([f.name for f in asked.parent.iterdir() if f.is_dir()], [])       # nothing stays behind
        for lux in (150, 50, 30, 31, 90):
            glance.notice_light(lux)
        self.assertEqual([line[3]['light'] for line in told], ['darker', 'brighter'])

    def test_closing_ends_a_glance_at_once(self):
        begun = time.monotonic()
        self.assertEqual(self.glance('exec sleep 20\n', still_open=lambda: False)[2], {})
        self.assertLess(time.monotonic() - begun, 5)
        with self.assertRaisesRegex(RuntimeError, 'no cameras available'):
            self.glance('echo "ERROR: no cameras available" >&2; exit 255\n')

    def test_the_deep_look_goes_home_and_nowhere_else(self):
        key = Path(self.stop.parent) / 'nexus.key'
        key.write_text('k\n')
        asked = []

        def opener(request, timeout):
            asked.append(request)
            return io.BytesIO(json.dumps({'output': [{'type': 'reasoning'}, {'type': 'message', 'content': [
                {'type': 'output_text', 'text': ' A rose in a glass. '}]}]}).encode())
        with mock.patch.object(rose_eye, 'HOME_KEY', key):
            self.assertEqual(rose_eye.describe(b'\xff\xd8x', 'the rose', opener), 'A rose in a glass.')
            with self.assertRaisesRegex(RuntimeError, 'not kept'):
                rose_eye.describe(b'\xff\xd8x', None, mock.Mock(side_effect=TimeoutError('timed out')))
        self.assertEqual(asked[0].full_url, 'http://192.168.100.106:8080/v1/responses')
        self.assertIn('the rose', json.loads(asked[0].data)['input'][0]['content'][0]['text'])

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
        line = sense.parse_line(sense.format_line(1, 'camera', 'objects.seen', {'cam': 'syra', 'n': 2}, 'potted_plant_in_the_middle(0.91)/person_on_the_left(0.80)'))
        self.assertEqual(ranker.fill_template(patterns['rose-eye-seen'], line), ('Your open eye sees: potted plant in the middle, person on the left.', True))
        line = sense.parse_line(sense.format_line(1, 'camera', 'light.changed', {'cam': 'syra', 'light': 'darker'}, ''))
        self.assertEqual(ranker.fill_template(patterns['rose-eye-light'], line), ('Your open eye notices that the room became darker.', True))
        for name in ('rose-eye-seen', 'rose-eye-light', 'rose-eye-rests'):
            ranker.validate_pattern(patterns[name], [])


if __name__ == '__main__':
    unittest.main()
