"""Tests for Rose's private journal wrapper on common/autonomy/journal_db.py."""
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
import rose_journal  # noqa: E402


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = Path(self.dir.name) / 'rose-journal' / 'journal.sqlite3'

    def ask(self, action, text=None, date=None, ids=None):
        return rose_journal.handle({'action': action, 'text': text, 'date': date, 'ids': ids}, path=self.db)

    def test_empty_journal_reads_cleanly_without_creating_db(self):
        self.assertEqual(self.ask('list'), {'ok': True, 'entries': []})
        self.assertEqual(self.ask('days'), {'ok': True, 'days': []})
        self.assertEqual(self.ask('archived'), {'ok': True, 'archived': []})
        self.assertFalse(self.db.exists())

    def test_add_list_days_condense_and_archived(self):
        a = self.ask('add', text='First morning on Syra.', date='2026-12-24')
        b = self.ask('add', text='Heard Tom speak twice.', date='2026-12-24')
        self.assertTrue(a['ok'] and b['ok'])
        self.assertEqual(self.db.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.db.parent.stat().st_mode & 0o777, 0o700)
        listed = self.ask('list', date='2026-12-24')['entries']
        self.assertEqual([e['text'] for e in listed], ['First morning on Syra.', 'Heard Tom speak twice.'])
        self.assertEqual(self.ask('days')['days'][0]['entries'], 2)
        c = self.ask('condense', ids=[a['id'], b['id']], text='Woke on Syra and spoke with Tom.')
        self.assertEqual((c['ok'], c['joined']), (True, 2))
        self.assertEqual([e['text'] for e in self.ask('list')['entries']], ['Woke on Syra and spoke with Tom.'])
        arch = self.ask('archived', date='2026-12-24')['archived']
        self.assertEqual(len(arch), 2)
        self.assertTrue(all(r['condensed_into'] == c['id'] for r in arch))

    def test_invalid_inputs_refused(self):
        for bad in ({'action': 'add', 'text': '   '}, {'action': 'list', 'date': 'not-a-date'}, {'action': 'nope'}):
            with self.assertRaises(ValueError):
                rose_journal.handle(bad, path=self.db)

    def test_cli_json_protocol(self):
        done = subprocess.run(
            [sys.executable, str(HERE / 'rose_journal.py')],
            input=json.dumps({'action': 'add', 'text': 'Hello journal.', 'date': '2026-12-24', 'ids': None}),
            text=True, capture_output=True, env=os.environ | {'ROSE_JOURNAL_PATH': str(self.db)},
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertTrue(out['ok'])
        self.assertEqual(out['day'], '2026-12-24')

    def test_discovered_by_the_chatbot(self):
        from core import Tools
        self.assertIn('rose_journal', [d['name'] for d in Tools(ROSE / 'calls').definitions()])


if __name__ == '__main__':
    unittest.main()
