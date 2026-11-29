"""views.py: a failing journalctl cursor must not silence a follower forever.

Gwyn, 2026-11-29, from Dushich's review of Rose's R04 (finding R1): with a
malformed cursor `journalctl --after-cursor` exits 1, and the reader used to
return [] on every call, with no log and no recovery.
"""
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import views  # noqa: E402


def result(rc, out='', err=''):
    return subprocess.CompletedProcess([], rc, out, err)


class ReanchorTests(unittest.TestCase):
    def reader(self, **kw):
        r = views.ViewReader('noobia-sense', backend='journald', **kw)
        r._journal_cursor = 'bad-cursor'
        r._tagged_journal_cursor = 'bad-cursor'
        return r

    def test_three_failures_reanchor_at_the_end(self):
        r = self.reader()
        err = io.StringIO()
        with mock.patch.object(views.subprocess, 'run', return_value=result(1, err='Failed to seek to cursor')), \
             mock.patch.object(r, '_get_journal_tail_cursor', return_value='tail-cursor'), \
             mock.patch.object(sys, 'stderr', err):
            for _ in range(2):
                self.assertEqual(r.read_new(), [])
                self.assertEqual(r._journal_cursor, 'bad-cursor')
            self.assertEqual(r.read_new(), [])
        self.assertEqual(r._journal_cursor, 'tail-cursor')
        self.assertEqual(r.reanchored, 1)
        self.assertIn('re-anchored', err.getvalue())

    def test_success_resets_the_failure_count(self):
        r = self.reader()
        line = json.dumps({'__CURSOR': 'c2', 'MESSAGE': 'NOOBIA P1 usb device.attached device=x'})
        answers = [result(1), result(1), result(0, out=line + '\n'), result(1), result(1)]
        with mock.patch.object(views.subprocess, 'run', side_effect=answers), \
             mock.patch.object(r, '_get_journal_tail_cursor', return_value='tail-cursor'):
            for _ in answers:
                r.read_new()
        self.assertEqual(r._journal_cursor, 'c2')       # never re-anchored
        self.assertEqual(getattr(r, 'reanchored', 0), 0)

    def test_tagged_reader_reanchors_independently(self):
        r = self.reader()
        with mock.patch.object(views.subprocess, 'run', return_value=result(1)), \
             mock.patch.object(r, '_get_journal_tail_cursor', return_value='tail-cursor'), \
             mock.patch.object(sys, 'stderr', io.StringIO()):
            for _ in range(3):
                r.read_new_tagged({'wpa_supplicant'})
        self.assertEqual(r._tagged_journal_cursor, 'tail-cursor')
        self.assertEqual(r._journal_cursor, 'bad-cursor')

    def test_a_hanging_journalctl_counts_too(self):
        r = self.reader()
        with mock.patch.object(views.subprocess, 'run', side_effect=subprocess.TimeoutExpired('journalctl', 5)), \
             mock.patch.object(r, '_get_journal_tail_cursor', return_value='tail-cursor'), \
             mock.patch.object(sys, 'stderr', io.StringIO()):
            for _ in range(3):
                self.assertEqual(r.read_new(), [])
        self.assertEqual(r._journal_cursor, 'tail-cursor')

    @unittest.skipUnless(shutil.which('journalctl'), 'needs journalctl')
    def test_real_journalctl_with_a_malformed_cursor(self):
        with tempfile.TemporaryDirectory() as td:
            r = self.reader(state_file=Path(td) / 'state.json')
            with mock.patch.object(sys, 'stderr', io.StringIO()):
                for _ in range(3):
                    r.read_new()
            self.assertNotEqual(r._journal_cursor, 'bad-cursor')
            self.assertEqual(r.reanchored, 1)
            saved = json.loads((Path(td) / 'state.json').read_text())
            self.assertEqual(saved['journal_cursor'], r._journal_cursor)   # survives a restart
            r.read_new()                                                    # works again
            self.assertEqual(r.reanchored, 1)


if __name__ == '__main__':
    unittest.main()
