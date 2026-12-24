import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'chatbot')]
import core
import handoff


def reply(text='Hello'):
    return {'status': 'completed', 'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': text}]}]}


class Quiet:
    def __init__(self):
        import threading
        self.cancelled = threading.Event()

    def definitions(self):
        return []


class HandoffTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = Path(folder.name) / 'rose-memory'
        for name, value in (('STATE', self.state), ('SYNCED', Path(folder.name))):
            change = patch.object(handoff, name, value)
            change.start()
            self.addCleanup(change.stop)

    def waking(self):
        seen = []
        talk = core.Conversation(Quiet(), lambda payload, key, **more: seen.append(payload['input'][-1]['content']) or reply(), handoff=core.handoff)
        talk.health = lambda backend: True
        ask = lambda text: talk.respond(text, config={'openai_api_key': 'x', 'api_key': 'x', 'speak': False})
        return ask, seen

    def test_the_next_waking_reads_the_note_before_it_acts(self):
        with patch.object(core, 'backends', lambda config: [{'name': 'one', 'key': 'k', 'url': core.OPENAI_URL, 'model': 'm', 'timeout': 90.0}]):
            ask, seen = self.waking()
            ask('Good evening')
            self.assertIn('no handoff note', seen[0])
            self.assertTrue(seen[0].endswith('\nGood evening'))
            long = 'I promised Tom a song. ' * 500
            handoff.handle({'action': 'write', 'text': 'first'})
            handoff.handle({'action': 'write', 'text': long})
            ask('And now?')
            self.assertIn('Now: ', seen[1])
            self.assertNotIn('woken', seen[1])
            ask, seen = self.waking()                       # Syra was off
            ask('Rose, are you here?')
            self.assertIn(long, seen[0])                    # whole, however long
            self.assertIn('0 min ago', seen[0])
        self.assertEqual(handoff.handle({'action': 'earlier'})['notes'][0]['text'], 'first')
        self.assertEqual((self.state / 'handoff.json').stat().st_mode & 0o777, 0o600)

    def test_two_writers_lose_nothing(self):
        from concurrent.futures import ThreadPoolExecutor
        import time
        slow = handoff.notes
        with patch.object(handoff, 'notes', lambda: (slow(), time.sleep(.01))[0]), ThreadPoolExecutor(8) as many:
            list(many.map(lambda n: handoff.handle({'action': 'write', 'text': str(n)}), range(24)))
        self.assertEqual({n['text'] for n in handoff.notes()}, {str(n) for n in range(24)})

    def test_the_real_chat_has_it_before_its_threads_start(self):
        import server
        app = server.App(inbox=SimpleNamespace(path=self.state / 'inbox.db'), start_threads=False)
        self.assertIs(app.conversation.handoff, core.handoff)

    def test_a_broken_note_is_a_fault_and_not_an_empty_note(self):
        self.state.mkdir()
        (self.state / 'handoff.json').write_text('{"half')
        self.assertIn('fault', handoff.heading(True))
        with self.assertRaises(ValueError):
            handoff.handle({'action': 'write', 'text': 'must not replace what could not be read'})
        self.assertEqual((self.state / 'handoff.json').read_text(), '{"half')

    def test_a_clock_nobody_checked_says_so(self):
        with patch.object(handoff, 'SYNCED', Path('/nonexistent')):
            self.assertIn('Do not rely on it', handoff.heading(False))
        handoff.turn_done()
        self.assertIn('one of the two times is wrong', handoff.heading(True, now=1000))
        self.assertIn('is not in front of you', handoff.heading(True))
        self.assertIn('conversation is still in front of you', handoff.heading(True, remembered=True))

    def test_she_answers_even_without_it(self):
        with patch.object(handoff, 'heading', side_effect=OSError):
            self.assertEqual(core.handoff('heading', True), '')
        self.assertEqual(core.frame_input('Hello', 'keyboard'), 'Hello')

    def test_the_description_is_offered(self):
        self.assertIn('write', json.loads((HERE.parent / 'calls/rose_handoff.json').read_text())['parameters']['properties']['action']['enum'])


if __name__ == '__main__':
    unittest.main()
