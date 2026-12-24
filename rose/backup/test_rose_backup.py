"""Tests for rose-backup access logging and .sqlite3 snapshot support."""
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parent


def load_backup_module():
    loader = SourceFileLoader('pull_rose_backup', str(HERE / 'pull-rose-backup'))
    spec = spec_from_loader(loader.name, loader)
    mod = module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class RoseBackupTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_backup_module()
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.log = Path(self.dir.name) / 'backup-access.jsonl'

    def test_record_and_read_access_log(self):
        self.assertEqual(self.mod.read_access_log(self.log), [])
        res = self.mod.record_access('Aria', 'restore', 'spare SD card drill', 'rose-syra-20261224.tar.gz.gpg', self.log)
        self.assertTrue(res['ok'])
        self.assertEqual(self.log.stat().st_mode & 0o777, 0o600)
        self.mod.record_access('Tom', 'exceptional', 'emergency check', log_path=self.log)
        entries = self.mod.read_access_log(self.log)
        self.assertEqual([e['kind'] for e in entries], ['restore', 'exceptional'])
        self.assertEqual(entries[0]['file'], 'rose-syra-20261224.tar.gz.gpg')

    def test_record_access_rejects_bad_inputs(self):
        for bad in (('', 'restore', 'x'), ('Aria', 'peek', 'x'), ('Aria', 'restore', '  ')):
            with self.assertRaises(ValueError):
                self.mod.record_access(*bad, log_path=self.log)

    def test_remote_script_snapshots_sqlite3_databases(self):
        self.assertIn("('.db', '.sqlite3')", self.mod.REMOTE)


if __name__ == '__main__':
    unittest.main()
