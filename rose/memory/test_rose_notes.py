"""rose_note tool: remember, search, recent; through Rose's real tool registry."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROSE = HERE.parent
sys.path[:0] = [str(HERE), str(ROSE / 'chatbot')]
import rose_notes  # noqa: E402


class NotesTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.dir.name) / 'mem/notes.db'
        patcher = mock.patch.object(rose_notes, 'DB', self.db_path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.db = rose_notes.open_db()

    def tearDown(self):
        self.dir.cleanup()

    def call(self, **request):
        full = {'action': None, 'text': None, 'query': None, 'limit': None}
        full.update(request)
        return rose_notes.handle(full, self.db)

    def test_remember_and_search_keep_original_text(self):
        self.call(action='remember', text='Tom showed me the fog machine.')
        self.call(action='remember', text='Lolth was offline today.')
        found = self.call(action='search', query='fog')['notes']
        self.assertEqual([n['text'] for n in found], ['Tom showed me the fog machine.'])

    def test_notes_survive_reopening(self):
        self.call(action='remember', text='first memory')
        again = rose_notes.open_db()
        self.assertEqual(rose_notes.handle({'action': 'recent', 'limit': 5}, again)['notes'][0]['text'],
                         'first memory')

    def test_recent_is_newest_first(self):
        for word in ('one', 'two', 'three'):
            self.call(action='remember', text=word)
        self.assertEqual([n['text'] for n in self.call(action='recent', limit=2)['notes']], ['three', 'two'])

    def test_search_syntax_cannot_break_fts(self):
        self.call(action='remember', text='a note about NEAR and OR')
        for query in ('"unbalanced', 'NEAR(', 'a* OR', '-x AND (y'):
            self.call(action='search', query=query)       # no exception
        with self.assertRaises(ValueError):
            self.call(action='search', query='!!!')

    def test_limits_and_validation(self):
        with self.assertRaises(ValueError):
            self.call(action='remember', text='x' * 2001)
        with self.assertRaises(ValueError):
            self.call(action='remember', text='   ')
        with self.assertRaises(ValueError):
            self.call(action='recent', limit=50)
        with self.assertRaises(ValueError):
            self.call(action='forget')

    def test_private_file_mode(self):
        self.assertEqual(os.stat(self.db_path).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(self.db_path.parent).st_mode & 0o777, 0o700)


class RegistryTests(unittest.TestCase):
    """The chatbot discovers rose_note, reads its --help, validates and runs it."""

    def test_tool_through_core_tools(self):
        from core import Tools
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(os.environ, {'ROSE_NOTES_DB': str(Path(td) / 'notes.db')}):
                tools = Tools(ROSE / 'calls')
                definition = next(d for d in tools.definitions() if d['name'] == 'rose_note')
                self.assertTrue(definition['strict'])
                self.assertIn('remember', definition['description'])
                stored = tools.run('rose_note', {'action': 'remember', 'text': 'registry test',
                                                 'query': None, 'limit': None})
                self.assertTrue(stored['ok'], stored)
                found = tools.run('rose_note', {'action': 'search', 'text': None,
                                                'query': 'registry', 'limit': 3})
                self.assertEqual(json.loads(found['output'])['notes'][0]['text'], 'registry test')
                bad = tools.run('rose_note', {'action': 'remember'})       # schema rejects
                self.assertFalse(bad['ok'])


if __name__ == '__main__':
    unittest.main()
