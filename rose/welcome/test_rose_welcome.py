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
        (d / 'chat/settings.json').write_text('{"mic_enabled": false, "api_key": "hidden-key"}')
        (d / 'chat/autonomy.disable').touch()
        self.d = d

    def ask(self, action, name=None):
        done = subprocess.run(['python3', str(self.d / 'welcome/rose_welcome.py')], input=json.dumps({'action': action, 'name': name}), text=True,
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


if __name__ == '__main__':
    unittest.main()
