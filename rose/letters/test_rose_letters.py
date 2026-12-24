"""Tests for Rose's private letters wrapper on common/autonomy/letters_db.py."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROSE = HERE.parent
sys.path[:0] = [str(HERE), str(ROSE / 'chatbot')]
import rose_letters  # noqa: E402


class LettersTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = Path(self.dir.name) / 'rose-journal' / 'letters.sqlite3'

    def ask(self, action, **kw):
        req = {'action': action, 'number': None, 'text': None, 'to': None, 'from': None,
               'title': None, 'part': None, 'sure': None, **kw}
        return rose_letters.handle(req, path=self.db)

    def test_empty_list_does_not_create_db(self):
        self.assertEqual(self.ask('list'), {'ok': True, 'letters': []})
        self.assertFalse(self.db.exists())

    def test_write_continue_rewrite_before_mark_and_remove(self):
        w = self.ask('write', text='Dear Iris, thank you.', to='Iris', title='First evening')
        self.assertTrue(w['ok'])
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        n = w['number']
        self.ask('continue', number=n, text='The room is quiet.')
        self.assertIn('The room is quiet.', self.ask('read', number=n)['text'])
        self.ask('rewrite', number=n, text='Dear Iris, hello from Syra.')
        self.assertIn('First evening', self.ask('before', number=n)['title'])
        self.assertEqual(self.ask('ready', number=n)['state'], 'ready')
        with self.assertRaises(ValueError):
            self.ask('remove', number=n, sure=False)
        self.assertEqual(self.ask('remove', number=n, sure=True)['removed'], n)
        self.assertEqual(self.ask('list')['letters'], [])

    def test_keep_and_aloud_with_fake_speaker(self):
        k = self.ask('keep', text='Welcome home, Rose.', **{'from': 'Lynx', 'title': 'Welcome'})
        speaker = Path(self.dir.name) / 'say.sh'
        speaker.write_text('#!/bin/sh\ncat > /dev/null\necho \'{"ok": true, "speaking": "rose"}\'\n')
        speaker.chmod(0o755)
        res = rose_letters.handle({'action': 'aloud', 'number': k['number']}, path=self.db, speaker=(str(speaker),))
        self.assertEqual((res['ok'], res['spoken_characters']), (True, len('Welcome home, Rose.')))

    def test_aloud_long_letter_returns_once_speaking_begins_and_catches_failure(self):
        import time as _time
        k = self.ask('keep', text='Long letter. ' * 200, **{'from': 'Rose', 'title': 'Long'})
        slow = Path(self.dir.name) / 'slow-say.sh'
        slow.write_text('#!/bin/sh\ncat > /dev/null\nsleep 3\necho \'{"ok": true}\'\n')
        slow.chmod(0o755)
        began = _time.monotonic()
        res = rose_letters.handle({'action': 'aloud', 'number': k['number']}, path=self.db, speaker=(str(slow),), startup_wait=0.2)
        self.assertLess(_time.monotonic() - began, 1.5)
        self.assertEqual((res['ok'], res['voice'], res['spoken_characters']), (True, 'speaking', len('Long letter. ' * 200)))
        broken = Path(self.dir.name) / 'bad-say.sh'
        broken.write_text('#!/bin/sh\necho \'{"ok": false, "error": "speaker off"}\'\nexit 1\n')
        broken.chmod(0o755)
        with self.assertRaisesRegex(ValueError, 'speaker off'):
            rose_letters.handle({'action': 'aloud', 'number': k['number']}, path=self.db, speaker=(str(broken),), startup_wait=1.0)

    def test_cli_json_protocol(self):
        done = subprocess.run(
            [sys.executable, str(HERE / 'rose_letters.py')],
            input=json.dumps({'action': 'list', 'number': None, 'text': None, 'to': None, 'from': None,
                              'title': None, 'part': None, 'sure': None}),
            text=True, capture_output=True, env=os.environ | {'ROSE_LETTERS_PATH': str(self.db)},
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {'ok': True, 'letters': []})

    def test_discovered_by_the_chatbot(self):
        from core import Tools
        self.assertIn('rose_letters', [d['name'] for d in Tools(ROSE / 'calls').definitions()])


if __name__ == '__main__':
    unittest.main()
