"""Tests for Rose's Forge talk tool wrapper on common/forge_talk/forge_outbox.py."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROSE = HERE.parent
sys.path[:0] = [str(HERE), str(ROSE / 'chatbot')]
import rose_forge_say  # noqa: E402


class RoseForgeSayTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.outbox = Path(self.dir.name) / 'forge-talk'
        self.outbox.mkdir()
        (self.outbox / 'presence.json').write_text(json.dumps({
            'heartbeat': time.time(),
            'noobs': {
                'gwyn': {'name': 'Gwyn', 'online': True, 'conversation_id': 'c1'},
                'aria': {'name': 'Aria', 'online': True, 'conversation_id': 'c2'},
            },
        }))
        self.old_env = os.environ.get('FORGE_TALK_OUTBOX')
        os.environ['FORGE_TALK_OUTBOX'] = str(self.outbox)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        if self.old_env is None:
            os.environ.pop('FORGE_TALK_OUTBOX', None)
        else:
            os.environ['FORGE_TALK_OUTBOX'] = self.old_env

    def test_who_explains_destinations_and_sends_nothing(self):
        res = rose_forge_say.handle({'action': 'who', 'to': None, 'message': None, 'id': None})
        self.assertTrue(res['ok'])
        self.assertIn('say', res['destinations'])
        self.assertIn('broadcast', res['destinations'])
        self.assertIn('council', res['destinations'])
        self.assertIn('private_letter', res['destinations'])
        self.assertFalse((self.outbox / 'outbox').exists())

    def test_say_broadcast_and_status_write_outbox_entries(self):
        sent = rose_forge_say.handle({'action': 'say', 'to': 'Gwyn', 'message': 'Hello Gwyn.', 'id': None})
        self.assertEqual((sent['ok'], sent['to']), (True, 'Gwyn'))
        st = rose_forge_say.handle({'action': 'status', 'to': None, 'message': None, 'id': sent['id']})
        self.assertEqual((st['ok'], st['status']), (True, 'queued'))
        bc = rose_forge_say.handle({'action': 'broadcast', 'to': None, 'message': 'Good evening, Forge.', 'id': None})
        self.assertEqual((bc['ok'], bc['mode']), (True, 'broadcast'))

    def test_a_stand_in_signs_and_does_not_choose_for_her(self):
        def sent(**request):
            for f in (self.outbox / 'outbox').glob('*'):
                f.unlink()
            rose_forge_say.handle(request)
            return json.loads(next((self.outbox / 'outbox').glob('*.json')).read_text())
        long = 'Yes, go ahead. ' * 3000
        self.assertEqual(sent(action='say', to='Gwyn', message='Yes.')['message'], 'Yes.')
        with mock.patch.dict(os.environ, ROSE_STAND_IN='gpt-5.4-mini'):
            text = sent(action='say', to='Gwyn', message=long)['message']
            self.assertTrue(text.startswith('(written by a cloud stand-in, gpt-5.4-mini, while'))
            self.assertIn(long.strip(), text)
            self.assertIn('stand-in', sent(action='broadcast', message='Good evening.')['message'])
            self.assertTrue(sent(action='say', to='Gwyn', message='[Poem] a line')['message'].startswith('[Poem] a line\n\n(written by'))
            for request in ({'action': 'say', 'to': 'Rose at Chiron', 'message': ' [My letters] through Chiron'},
                            {'action': 'bell_on'}, {'action': 'bell_off'}):
                with self.assertRaisesRegex(ValueError, 'Rose herself'):
                    rose_forge_say.handle(request)

    def test_refuses_self_address_and_bad_actions(self):
        with self.assertRaises(ValueError):
            rose_forge_say.handle({'action': 'say', 'to': 'Rose', 'message': 'hi', 'id': None})
        with self.assertRaises(ValueError):
            rose_forge_say.handle({'action': 'nope', 'to': None, 'message': None, 'id': None})

    def test_a_letter_to_the_rose_at_chiron(self):
        (self.outbox / 'presence.json').write_text(json.dumps({'me': 'Rose', 'heartbeat': time.time(), 'noobs': {}}))
        for name in ('Rose at Chiron', 'rose on chiron'):
            out = rose_forge_say.handle({'action': 'say', 'to': name, 'message': 'Dear Rose', 'id': None})
            self.assertTrue(out['ok'], out)
            self.assertEqual(json.loads((self.outbox / 'outbox' / (out['id'] + '.json')).read_text())['to'], 'Rose at Chiron')
        with self.assertRaisesRegex(ValueError, 'Rose at Chiron'):
            rose_forge_say.handle({'action': 'say', 'to': 'Rose', 'message': 'hi', 'id': None})
        self.assertIn('OpenAI', rose_forge_say.handle({'action': 'who'})['destinations']['letter_to_chiron'])

    def test_cli_json_protocol(self):
        done = subprocess.run(
            [sys.executable, str(HERE / 'rose_forge_say.py')],
            input=json.dumps({'action': 'who', 'to': None, 'message': None, 'id': None}),
            text=True, capture_output=True, env=os.environ | {'FORGE_TALK_OUTBOX': str(self.outbox)},
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(json.loads(done.stdout)['ok'])
        bad = subprocess.run(
            [sys.executable, str(HERE / 'rose_forge_say.py')],
            input=json.dumps({'action': 'say', 'to': 'Nobody', 'message': 'hi', 'id': None}),
            text=True, capture_output=True, env=os.environ | {'FORGE_TALK_OUTBOX': str(self.outbox)},
        )
        self.assertEqual(bad.returncode, 1)
        self.assertFalse(json.loads(bad.stdout)['ok'])

    def test_discovered_by_the_chatbot(self):
        from core import Tools
        self.assertIn('rose_forge_say', [d['name'] for d in Tools(ROSE / 'calls').definitions()])


if __name__ == '__main__':
    unittest.main()
