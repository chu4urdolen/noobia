"""Lent for the moment: Rose feels it, and nothing of it stays or goes far away."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
import lent  # noqa: E402

HOME = {'name': 'nexus', 'key': 'k', 'url': 'http://192.168.100.106:8080/v1/responses', 'model': 'm', 'timeout': 45.0}
FAR = {'name': 'openai', 'key': 'k', 'url': core.OPENAI_URL, 'model': 'far', 'timeout': 90.0}


class LentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.box = Path(folder.name)
        self.place, self.mode = self.box / 'lent.json', self.box / 'mode.json'
        self.mode.write_text(json.dumps({'mode': 'choreography', 'expires_at': 5000}))

    def put(self, text='the room got darker', now=1000, expires=2000, sense='light'):
        lent.put({'from': 'Lynx', 'sense': sense, 'text': text, 'expires_at': expires}, now=now, place=self.place)

    def felt(self, now):
        return lent.felt(now=now, place=self.place, mode=self.mode)

    def test_it_is_felt_for_a_moment_and_then_gone(self):
        self.put()
        self.assertEqual(self.place.stat().st_mode & 0o777, 0o600)
        self.assertIn('Lynx, light, 20 s ago: the room got darker', self.felt(1020))
        self.assertEqual(self.felt(1061), '')
        self.assertFalse(self.place.exists())

    def test_the_end_of_the_loan_or_of_the_choreography_ends_it(self):
        self.put(expires=1010)
        self.assertEqual(self.felt(1011), '')
        self.put()
        self.mode.write_text(json.dumps({'mode': 'normal'}))
        self.assertEqual(self.felt(1001), '')
        self.assertFalse(self.place.exists())
        with self.assertRaises(ValueError):
            self.put(now=3000)

    def test_only_the_newest_line_of_each_sense(self):
        self.put('dark')
        self.put('bright', now=1005)
        self.put('still', now=1005, sense='motion')
        text = self.felt(1006)
        self.assertNotIn('dark', text)
        self.assertIn('bright', text)
        self.assertIn('still', text)

    def talk(self, chain):
        asked, events = [], []

        class Tools:
            cancelled = threading.Event()

            def definitions(self):
                return []

        def request(payload, key, **_):
            asked.append(payload)
            if chain[0] is HOME and payload['model'] == 'm' and len(chain) > 1:
                raise core.BackendUnavailable('away')
            return {'status': 'completed', 'output': [{'type': 'reasoning', 'summary': [{'text': 'Lynx says SECRET-DARK'}]},
                    {'type': 'message', 'role': 'assistant', 'content': [{'type': 'output_text', 'text': 'I feel the evening.'}]}]}
        chat = core.Conversation(Tools(), request, emit=events.append, kept_in=self.box / 'conversation.json')
        chat.health = lambda backend: True
        with mock.patch.object(core, 'backends', return_value=chain), mock.patch.object(core, 'life_story', return_value=''), \
                mock.patch.object(lent, 'felt', return_value='Lynx, light: SECRET-DARK'):
            chat.respond('How is the room?', config={'speak': False})
        return asked, events

    def test_her_mind_at_home_feels_it_and_nothing_keeps_it(self):
        asked, events = self.talk([HOME])
        self.assertIn('SECRET-DARK', asked[0]['instructions'])
        self.assertIn('I feel the evening.', (self.box / 'conversation.json').read_text())
        self.assertNotIn('SECRET-DARK', (self.box / 'conversation.json').read_text())
        self.assertNotIn('SECRET-DARK', json.dumps(events))         # the events are what the daily log keeps

    def test_a_model_far_away_never_gets_it(self):
        asked, _ = self.talk([HOME, FAR])
        self.assertEqual([p['model'] for p in asked], ['m', 'far'])
        self.assertNotIn('SECRET-DARK', json.dumps(asked[1]))


if __name__ == '__main__':
    unittest.main()
