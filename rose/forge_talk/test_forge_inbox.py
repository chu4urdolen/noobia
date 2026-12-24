"""What other Noobs say to Rose on Syra, through the real commands."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
FILE = HERE / 'forge_inbox.py'


class ForgeInboxTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.env = {**os.environ, 'XDG_STATE_HOME': folder.name}
        self.db = Path(folder.name, 'rose-forge/inbox.sqlite3')

    def run_(self, request, *words):
        done = subprocess.run([sys.executable, str(FILE if words else HERE / 'rose_forge_say.py'), *words], input=json.dumps(request), capture_output=True, text=True, env=self.env)
        out = json.loads(done.stdout)
        self.assertEqual(done.returncode, 0 if out['ok'] else 1)
        return out

    def put(self, key, text='Hello Rose', source='Gwyn'):
        return self.run_({'source': source, 'id': key, 'text': text}, 'put')

    def read(self, **more):
        return self.run_({'action': 'read', 'number': None, 'part': None, **more})

    def test_a_retry_does_not_double_and_a_changed_message_is_refused(self):
        self.assertEqual(self.put('forge-1'), {'ok': True, 'id': 'forge-1', 'parts': 1, 'new': True})
        with ThreadPoolExecutor(6) as pool:
            again = list(pool.map(lambda _: self.put('forge-1'), range(6)))
        self.assertTrue(all(a == {'ok': True, 'id': 'forge-1', 'parts': 1, 'new': False} for a in again))
        self.assertFalse(self.put('forge-1', 'other words')['ok'])
        self.assertFalse(self.put('forge-1', source='Aria')['ok'])
        self.assertEqual(self.run_({'action': 'received'})['unread'], 1)

    def test_many_at_once_are_all_kept(self):
        with ThreadPoolExecutor(8) as pool:
            self.assertTrue(all(r['ok'] for r in pool.map(lambda i: self.put(f'm{i}'), range(16))))
        self.assertEqual(self.run_({'action': 'received'})['unread'], 16)

    def test_a_long_letter_is_read_whole_in_order(self):
        text = '\n'.join(f'Line {i}: ☁️ words for Rose, one after the other' for i in range(700))
        parts = self.put('long', text)['parts']
        self.assertGreater(parts, 3)
        self.put('next', 'second', 'Iris')
        got = [self.read()['message'] for _ in range(parts)]
        self.assertEqual(''.join(m['text'] for m in got), text)
        self.assertEqual([m['part'] for m in got], list(range(1, parts + 1)))
        last = self.read()
        self.assertEqual((last['message']['from'], last['message']['text'], last['still_unread']), ('Iris', 'second', 0))
        self.assertIsNone(self.read()['message'])
        self.assertEqual(self.read(number=1, part=2)['message']['text'], got[1]['text'])      # she can open it again
        self.assertFalse(self.read(number=1, part=99)['ok'])
        self.assertFalse(self.read(number=77)['ok'])

    def test_text_without_spaces_is_not_lost(self):
        self.put('x', 'x' * 15000)
        self.assertEqual(sum(len(self.read()['message']['text']) for _ in range(3)), 15000)

    def test_bad_input_is_refused_and_the_file_is_private(self):
        for bad in ({}, {'source': 'Gwyn', 'id': 'a'}, {'source': 'Gwyn', 'id': 'a', 'text': ' '}, {'source': 'A\nB', 'id': 'a', 'text': 'x'}, []):
            self.assertFalse(self.run_(bad, 'put')['ok'])
        self.put('a')
        self.assertEqual(stat.S_IMODE(self.db.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.db.parent.stat().st_mode), 0o700)

    def turn(self, done=True):
        code = f"import sys; sys.path.insert(0, {str(HERE.parent / 'memory')!r}); import handoff; print(handoff.heading(False)){'; handoff.turn_done()' if done else ''}"
        return subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, env=self.env, check=True).stdout

    def test_words_arrive_once_with_the_next_turn_and_again_if_it_failed(self):
        self.assertEqual(len(self.turn().splitlines()), 1)
        self.assertFalse(self.db.exists())            # looking makes nothing
        self.put('a', 'The kettle is on.')
        self.put('b', 'Good evening.', 'Iris')
        for done in (False, True):
            said = self.turn(done)
            self.assertIn('Gwyn to you', said)
            self.assertIn('The kettle is on.', said)
            self.assertIn('Good evening.', said)
        self.assertEqual(len(self.turn().splitlines()), 1)
        self.assertEqual(self.run_({'action': 'received'})['unread'], 0)

    def test_a_long_message_comes_whole_over_several_turns_and_the_next_waits_its_turn(self):
        text = 'word ' * 3000
        parts = self.put('long', text)['parts']
        self.put('b', 'After the long one.', 'Iris')
        turns = [self.turn() for _ in range(parts)]
        self.assertEqual(sum(t.count('word ') for t in turns), 3000)
        self.assertIn('More is waiting', turns[0])
        self.assertIn('After the long one.', ''.join(turns) + self.turn())

    def test_many_tiny_notes_do_not_fill_a_turn(self):
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda i: self.put(f't{i}', 'hi'), range(150)))
        said = self.turn()
        self.assertLess(len(said), 7000)
        self.assertIn('More is waiting', said)
        turns = 1
        while self.run_({'action': 'received'})['unread']:
            said += self.turn()
            turns += 1
        self.assertEqual((said.count(': hi'), turns), (150, 2))

    def test_a_broken_file_is_a_fault_and_never_silence(self):
        self.put('a')
        self.db.write_bytes(b'broken' * 500)
        self.assertIn('That is a fault', self.turn())


if __name__ == '__main__':
    unittest.main()
