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
        for name, value in dict(CHOICE=home / 'eye.json', STOP=self.stop, LOCK=home / 'lock', WANTED=home / 'wanted', Sign=Sign).items():
            patch = mock.patch.object(rose_eye, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(rose_eye.subprocess, 'run', return_value=mock.Mock(returncode=0, stdout=b'\xff\xd8x'))
        self.run_ = patch.start()
        self.addCleanup(patch.stop)

    def test_open_means_open_also_after_a_restart_until_closed(self):
        self.assertEqual(rose_eye.handle({'action': 'show'}, '')['eye'], 'closed')
        self.assertIn('open', rose_eye.handle({'action': 'open'}, '')['eye'])
        with mock.patch.object(rose_eye.eye, 'boot', return_value='another start'):
            self.assertTrue(rose_eye.opened())
        self.assertEqual(rose_eye.handle({'action': 'close'}, '')['eye'], 'closed')
        self.assertFalse(rose_eye.opened())

    def test_she_can_see_that_nobody_uses_the_camera(self):
        self.assertEqual(rose_eye.handle({'action': 'show'}, '')['using_the_camera_now'], 'nobody')
        program = Path(self.stop.parent) / 'rpicam-still'
        program.write_text('#!/bin/sh\nread line\n')
        program.chmod(0o755)
        with subprocess.Popen([program], stdin=subprocess.PIPE) as running:
            time.sleep(.3)
            self.assertEqual(rose_eye.handle({'action': 'show'}, '')['using_the_camera_now'], ['rpicam-still'])
            running.communicate(b'\n')

    def test_a_stand_in_looks_but_never_opens(self):
        with self.assertRaisesRegex(ValueError, 'stand-in'):
            rose_eye.handle({'action': 'open'}, 'gpt')
        rose_eye.handle({'action': 'close'}, 'gpt')
        self.assertEqual(self.shown, [])
        with mock.patch.object(rose_eye, 'describe', return_value=('a room', 'a mind')), mock.patch.object(rose_eye, 'far_mind', return_value=None):
            self.assertEqual(rose_eye.handle({'action': 'look'}, 'gpt')['seen'], 'a room')
        self.assertEqual(self.shown, [True, False])             # the sign, as always

    def test_switched_off_in_the_house(self):
        rose_eye.handle({'action': 'open'}, '')
        self.stop.touch()
        for action in ('open', 'look'):
            with self.assertRaisesRegex(ValueError, 'Ask Tom'):
                rose_eye.handle({'action': action}, '')
        self.assertIn('switched it off', rose_eye.handle({'action': 'show'}, '')['eye'])

    def test_one_look_with_the_sign_before_and_dark_after(self):
        with mock.patch.object(rose_eye, 'describe', side_effect=lambda picture, at, far: ((self.shown[-1], at, far), 'a mind')), \
                mock.patch.object(rose_eye, 'far_mind', return_value='far'):
            self.assertEqual(rose_eye.handle({'action': 'look', 'at': 'the vase'}, '')['seen'], (False, 'the vase', 'far'))      # dark while it is described
            self.assertEqual(rose_eye.handle({'action': 'look', 'only_at_home': True}, '')['seen'][2], None)
        self.assertEqual(self.shown, [True, False] * 2)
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

    def watcher(self, script):
        """The camera is a small shell script; what it prints is what the chip would say."""
        self.told, self.now = [], 1000.0
        with mock.patch.object(rose_eye, 'CHIP', HERE.parent / 'camera/imx500_mobilenet_ssd.json'):
            watcher = rose_eye.Watcher(self.sign(), lambda *line: self.told.append(line), ['/bin/sh', '-c', script], clock=lambda: self.now)
        self.addCleanup(watcher.stop)
        rose_eye.handle({'action': 'open'}, '')
        return watcher

    def until(self, watcher, state, tries=100):
        for _ in range(tries):
            if watcher.step() == state:
                return
            time.sleep(.02)
        self.fail(f'never: {state}')

    def test_watching_tells_only_what_is_new_and_steady(self):
        watcher = self.watcher('exec sleep 60')
        person, cup = [0, .7, 1, 1, .8, 0, 1], [0, 0, 1, .2, .9, 46, 1]
        def see(numbers, times):
            for _ in range(times):
                self.now += .5
                watcher.take({'CnnOutputTensor': numbers, 'Lux': 100}, self.now)
        watcher.step()
        see(cup, 2)                                             # twice is not steady yet
        self.assertEqual(watcher.news, {})
        see(person, 600)
        self.assertEqual(list(watcher.news), ['person_on_the_right'])
        watcher.heard = self.now
        self.assertEqual(watcher.step(), 'watching')
        self.assertEqual([line[4] for line in self.told], ['person_on_the_right(0.80)'])
        see(person, 1200)                                       # ten minutes later still there: nothing to tell
        self.assertEqual(watcher.news, {})
        see([0, .1, 1, .3, .8, 0, 1], 5)
        self.assertEqual(list(watcher.news), ['person_on_the_left'])
        for lux in (150, 50, 100, 50, 50, 55, 60, 90, 90, 90):  # a shadow passes, then a lamp goes off and on
            watcher.notice_light(lux)
        self.assertEqual([line[3]['light'] for line in self.told[1:]], ['darker', 'brighter'])

    def test_with_somebody_in_view_only_a_lamp_changes_the_light(self):
        watcher = self.watcher('exec sleep 60')
        for lux in [100] * 5 + [50] * 5 + [160] * 5 + [20] * 5:
            self.now += .5
            watcher.take({'CnnOutputTensor': [0, .7, 1, 1, .8, 0, 1], 'Lux': lux}, self.now)
        self.assertEqual([line[3]['light'] for line in self.told], ['darker'])

    def test_somebody_who_leaves_and_comes_back(self):
        watcher = self.watcher('exec sleep 60')
        def see(numbers, seconds):
            for _ in range(seconds * 2):
                self.now += .5
                watcher.take({'CnnOutputTensor': numbers}, self.now)
        def news():
            names, watcher.news = list(watcher.news), {}
            return names
        person, weak, empty = [0, .7, 1, 1, .8, 0, 1], [0, .7, 1, 1, .42, 0, 1], [0, .7, 1, 1, .1, 0, 1]
        see(weak, 3)
        self.assertEqual(news(), ['person_on_the_right'])
        see(empty, 10); see(person, 5)
        self.assertEqual((news(), self.told), ([], []))         # only ten seconds away
        see(empty, 100)
        self.assertEqual([line[2] for line in self.told], ['person.left'])      # once
        see(person, 3)
        self.assertEqual(news(), ['person_on_the_right'])

    def test_closing_ends_it_at_once_and_a_deep_look_gets_the_camera(self):
        watcher = self.watcher("while true; do echo '{\"CnnOutputTensor\": [0, 0, 1, 1, 0.1, 0, 1]}'; sleep .05; done")
        self.until(watcher, 'watching')
        child = watcher.child
        rose_eye.WANTED.touch()
        self.assertEqual(watcher.step(), 'lent for a deep look')
        self.assertIsNotNone(child.poll())
        with rose_eye.camera_for_a_moment(0):                   # it is free
            self.assertEqual(watcher.step(), 'lent for a deep look')
        self.until(watcher, 'watching')
        child = watcher.child
        rose_eye.handle({'action': 'close'}, '')
        self.assertEqual(watcher.step(), 'closed')
        self.assertIsNotNone(child.poll())
        self.assertFalse(self.shown[-1])

    def test_a_camera_that_does_not_answer_rests_until_she_opens_again(self):
        watcher = self.watcher('exit 1')
        for _ in range(rose_eye.eye.MAX_FAILURES):
            self.until(watcher, 'the camera does not answer')
            self.now += rose_eye.PATIENCE_S
        self.assertEqual(watcher.step(), 'resting')
        self.assertEqual([line[2] for line in self.told], ['unavailable'])
        self.assertFalse(self.shown[-1])
        time.sleep(.01)
        rose_eye.handle({'action': 'open'}, '')
        self.assertEqual(watcher.step(), 'starting')
        self.assertEqual(watcher.failures, 0)                   # three fresh tries
        watcher.stop()
        silent = self.watcher('exec sleep 60')
        silent.step()
        self.now += rose_eye.FIRST_S - 1
        self.assertEqual(silent.step(), 'watching')             # the first start may take minutes
        self.now += 2
        self.assertEqual(silent.step(), 'the camera does not answer')

    def test_no_watching_without_the_sign(self):
        watcher = self.watcher('exec sleep 60')
        self.sign.works = False
        for _ in range(20):                                     # after a start the screens may need minutes
            self.assertEqual(watcher.step(), 'the sign cannot be shown yet')
            self.assertIsNone(watcher.child)
            self.now += rose_eye.PATIENCE_S
        self.sign.works = True
        self.assertEqual(watcher.step(), 'starting')

    def test_the_deep_look_goes_home_first(self):
        key = Path(self.stop.parent) / 'nexus.key'
        key.write_text('k\n')
        asked = []

        def opener(request, timeout):
            asked.append(request)
            return io.BytesIO(json.dumps({'output': [{'type': 'reasoning'}, {'type': 'message', 'content': [
                {'type': 'output_text', 'text': ' A rose in a glass. '}]}]}).encode())
        with mock.patch.object(rose_eye, 'HOME_KEY', key):
            self.assertEqual(rose_eye.describe(b'\xff\xd8x', 'the rose', opener), ('A rose in a glass.', 'your home model on Nexus'))
            waited = []

            def busy(request, timeout):
                waited.append((request.full_url, timeout, json.loads(request.data)['model']))
                if 'far' not in request.full_url:
                    raise TimeoutError('timed out')
                return opener(request, timeout)
            words, mind = rose_eye.describe(b'\xff\xd8x', None, busy, far=('https://far/v1/responses', 'cloud-mind', 'f'))
            self.assertEqual((words, waited), ('A rose in a glass.', [(rose_eye.HOME_MIND, 15, rose_eye.HOME_MODEL), ('https://far/v1/responses', 90, 'cloud-mind')]))
            self.assertIn('cloud-mind in the cloud', mind)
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
