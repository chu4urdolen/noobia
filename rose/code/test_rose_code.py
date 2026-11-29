"""rose_code: Codex in Rose's workspace, Nexus first, every task committed, reported once."""
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROSE = HERE.parent
sys.path[:0] = [str(HERE), str(ROSE / 'chatbot')]
import rose_code  # noqa: E402
from inbox import Inbox  # noqa: E402

FAKE_CODEX = '''#!/bin/sh
# Fake Codex: record the arguments, write a file in the workspace, answer.
echo "$@" > "$ROSE_FAKE_ARGS"
env | grep -c NEXUS_INFERENCE_KEY >> "$ROSE_FAKE_ARGS"
echo 'echo hello' > blink.sh
echo "codex"
echo "Created blink.sh."
echo "tokens used"
echo "1,234"
'''


class CodeTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        d = Path(self.dir.name)
        fake = d / 'codex'
        fake.write_text(FAKE_CODEX)
        fake.chmod(0o755)
        (d / 'nexus.key').write_text('secret-key\n')
        self.args = d / 'args'
        self.inbox = d / 'inbox.db'
        patches = [mock.patch.object(rose_code, 'STATE', d / 'state'),
                   mock.patch.object(rose_code, 'WORKSPACE', d / 'rose-code'),
                   mock.patch.object(rose_code, 'CODEX', str(fake)),
                   mock.patch.object(rose_code, 'NEXUS_KEY', d / 'nexus.key'),
                   mock.patch.dict(os.environ, {'ROSE_FAKE_ARGS': str(self.args)})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.dir.cleanup()

    def run_job(self, available=True, task='Write blink.sh'):
        job_id = rose_code.start(task, spawn=False)['job_id']
        return job_id, rose_code.execute(job_id, self.inbox, available=lambda: available)

    def test_nexus_first_and_the_change_is_committed(self):
        job_id, record = self.run_job(available=True)
        args = self.args.read_text().splitlines()
        self.assertIn('model_provider=nexus', args[0])
        self.assertIn('--sandbox workspace-write', args[0])
        self.assertEqual(args[1], '1')                                   # key passed to Codex only via env
        self.assertEqual((record['state'], record['backend']), ('finished', 'nexus'))
        self.assertEqual(record['changed'], ['A\tblink.sh'])
        log = rose_code.git('log', '--oneline').stdout
        self.assertIn(job_id, log)
        item = Inbox(self.inbox).next()
        self.assertEqual((item.kind, item.source), ('tool', 'code'))
        self.assertIn(job_id, item.text)
        self.assertIn('on nexus', item.text)
        self.assertIn('Created blink.sh.', item.text)
        self.assertNotIn('tokens used', item.text)
        self.assertNotIn('secret-key', item.text)

    def test_chatgpt_when_nexus_does_not_answer(self):
        _, record = self.run_job(available=False)
        self.assertEqual(record['backend'], 'chatgpt')
        args = self.args.read_text().splitlines()
        self.assertNotIn('model_provider=nexus', args[0])
        self.assertEqual(args[1], '0')                                   # no Nexus key in its env

    def test_reported_once_and_one_job_at_a_time(self):
        job_id = rose_code.start('first', spawn=False)['job_id']
        with self.assertRaises(ValueError):
            rose_code.start('second', spawn=False)
        rose_code.execute(job_id, self.inbox, available=lambda: True)
        rose_code.execute(job_id, self.inbox, available=lambda: True)    # duplicate completion
        self.assertEqual(Inbox(self.inbox).open_count(), 1)
        rose_code.start('now allowed', spawn=False)

    def test_time_limit(self):
        Path(rose_code.CODEX).write_text('#!/bin/sh\nsleep 30\n')
        with mock.patch.object(rose_code, 'LIMIT_S', 1):
            _, record = self.run_job()
        self.assertEqual((record['state'], record['exit_code']), ('failed', 124))

    def test_validation_and_private_state(self):
        for bad in ('', ' ', 'x' * 4001):
            with self.assertRaises(ValueError):
                rose_code.start(bad, spawn=False)
        job_id = rose_code.start('ok', spawn=False)['job_id']
        self.assertEqual(os.stat(rose_code.path_of(job_id)).st_mode & 0o777, 0o600)
        for bad in ('../x', 'job-1', None):
            with self.assertRaises(ValueError):
                rose_code.path_of(bad)

    def test_discovered_by_the_chatbot(self):
        from core import Tools
        self.assertIn('rose_code', [d['name'] for d in Tools(ROSE / 'calls').definitions()])


if __name__ == '__main__':
    unittest.main()
