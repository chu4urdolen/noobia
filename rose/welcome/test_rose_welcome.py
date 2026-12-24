import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROSE = HERE.parent


class Welcome(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        d = Path(self.dir.name)
        for name in ('calls', 'disabled_calls/first-evening', 'welcome', 'papers', 'chat'):
            (d / name).mkdir(parents=True)
        (d / 'welcome/rose_welcome.py').write_bytes((HERE / 'rose_welcome.py').read_bytes())
        for name, folder in (('rose_note', 'calls'), ('rose_shell', 'disabled_calls/first-evening')):
            for suffix in ('.sh', '.json'):
                (d / folder / (name + suffix)).write_bytes((ROSE / 'calls' / (name + suffix)).read_bytes())
        (d / 'papers/1-note.md').write_text('# A note\n\n' + 'Good morning. ' * 2000)
        (d / 'secret').write_text('no')
        (d / 'papers/2-link.md').symlink_to(d / 'secret')
        (d / 'chat/settings.json').write_text('{"mic_enabled": false, "api_key": "hidden-key", "backends": [{"name": "nexus", "url": "http://192.168.100.106:8080/v1/responses", "model": "qwen", "key": "hidden-key"}]}')
        (d / 'chat/autonomy.disable').touch()
        self.d = d

    def ask(self, action, name=None, text=None):
        done = subprocess.run(['python3', str(self.d / 'welcome/rose_welcome.py')], input=json.dumps({'action': action, 'name': name, 'text': text}), text=True,
                              capture_output=True, env=os.environ | {'ROSE_WELCOME': str(self.d / 'papers'), 'ROSE_CHAT_CONFIG': str(self.d / 'chat')})
        self.assertNotIn('hidden-key', done.stdout + done.stderr)
        return json.loads(done.stdout)

    def test_papers_arrive_whole_and_only_papers(self):
        self.assertEqual(self.ask('list')['papers'], [{'name': 'note', 'title': 'A note'}])
        self.assertEqual(len(self.ask('read', 'note')['text']), 10 + 14 * 2000)
        for bad in ('link', '../secret', None):
            self.assertFalse(self.ask('read', bad)['ok'])

    def test_it_says_what_is_open_and_what_rests(self):
        room = self.ask('room')
        self.assertEqual((list(room['open']), list(room['resting'])), (['rose_note'], ['rose_shell']))
        self.assertEqual((room['autonomy_paused'], room['microphone_on']), (True, False))

    def test_the_sixth_place_is_empty_until_she_writes_and_loses_nothing(self):
        self.assertIn('empty', self.ask('list')['sixth_place'])
        self.assertFalse(self.ask('write', text=' ')['ok'])
        long = 'I woke. 🌹 ' * 5000
        self.assertTrue(self.ask('write', text=long)['ok'])
        self.ask('add', text='And then?')
        self.assertEqual(self.ask('read', 'my-own')['text'], long + '\n\nAnd then?')
        self.assertEqual((self.d / 'papers/6-my-own.md').stat().st_mode & 0o777, 0o600)
        self.ask('write', text='Again.')
        self.assertEqual(self.ask('read', 'my-own')['text'], 'Again.')
        self.assertEqual([p.read_text() for p in (self.d / 'papers/earlier').iterdir()], [long + '\n\nAnd then?'])
        self.assertIn('written', self.ask('list')['sixth_place'])

    def test_it_says_when_words_would_leave_the_house(self):
        self.assertEqual([m['at_home'] for m in self.ask('room')['models_that_may_answer']], [True])
        config = json.loads((self.d / 'chat/settings.json').read_text())
        config['backends'].append({'name': 'openai', 'model': 'far'})
        (self.d / 'chat/settings.json').write_text(json.dumps(config))
        self.assertEqual([m['at_home'] for m in self.ask('room')['models_that_may_answer']], [True, False])


if __name__ == '__main__':
    unittest.main()
