import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import for_tom


class ForTomTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(for_tom, 'FILE', Path(folder.name) / 'sub/for-tom.json')
        patch.start()
        self.addCleanup(patch.stop)

    def run_(self, *argv, stdin=''):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch('sys.stdin', io.StringIO(stdin)):
            return for_tom.main(list(argv)), out.getvalue()

    def test_from_a_wish_to_done(self):
        self.assertEqual(self.run_('list'), (0, 'nothing\n'))
        self.run_('add', 'A box', '--by', 'Iris', '--kind', 'hands', '--steps', '-', stdin='Measure.\n\nPrint.\n')
        self.assertEqual(for_tom.read()[0]['steps'], ['Measure.', 'Print.'])
        self.assertEqual(for_tom.FILE.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.run_('done', '1', '--by', 'Tom', '--answer', 'printed')[0], 0)
        self.assertEqual(self.run_('list')[1], 'nothing\n')
        self.assertIn('printed', self.run_('list', '--all')[1])
        self.run_('open', '1', '--by', 'Iris')
        self.assertIn('A box', self.run_('list')[1])
        self.run_('drop', '1', '--by', 'Iris')
        self.assertEqual(for_tom.read(), [])

    def test_what_comes_back_every_day_is_never_done(self):
        for_tom.add('The cable', 'Lynx', 'daily')
        code, words = self.run_('done', '1', '--by', 'Tom')
        self.assertEqual((code, for_tom.read()[0]['done']), (2, None))
        self.assertIn('every day', words)

    def test_an_unknown_number_and_a_broken_change_leave_the_list_alone(self):
        for_tom.add('One', 'Gwyn', 'buy')
        self.assertEqual(self.run_('done', '7', '--by', 'Tom')[0], 2)
        with self.assertRaises(ValueError):
            for_tom.add('Two', 'Gwyn', 'magic')
        self.assertEqual(len(for_tom.read()), 1)

    def test_the_one_who_asked_is_told(self):
        with mock.patch.object(for_tom.subprocess, 'run') as run:
            for_tom.tell({'id': 3, 'title': 'A box', 'by': 'Iris', 'answer': 'blue'})
        self.assertEqual(run.call_args.args[0][-2:], ['Iris', '-'])
        self.assertIn('He writes: blue', run.call_args.kwargs['input'])


if __name__ == '__main__':
    unittest.main()
