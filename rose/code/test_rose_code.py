"""rose_code: Codex in Rose's workspace, Nexus first, every task committed, reported once."""
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROSE = HERE.parent
sys.path[:0] = [str(HERE), str(ROSE / 'chatbot')]
import rose_code  # noqa: E402
from inbox import Inbox  # noqa: E402

if rose_code.missing() or rose_code.Room(tempfile.gettempdir(), workspace_mb=10 ** 9).run(['true'], limit_s=10).code:
    raise unittest.SkipTest('no room can be built here (bubblewrap and a systemd user session are needed)')

FAKE_CODEX = '''#!/bin/sh
# Fake Codex: record the arguments, write a file in the workspace, answer.
echo "$@" > args
env > environment
cat /home/*/.config/rose-chat/nexus.key /home/*/.codex/auth.json /home/*/.ssh/* > found 2>/dev/null
ls /noobia >> found 2>/dev/null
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
        (d / 'rose-code').mkdir()
        fake = d / 'rose-code' / 'fake-codex'                   # the only place a room can see that a test may write to
        fake.write_text(FAKE_CODEX)
        fake.chmod(0o755)
        (d / 'nexus.key').write_text('secret-key\n')
        self.ws = d / 'rose-code'
        self.inbox = d / 'inbox.db'
        patches = [mock.patch.object(rose_code, 'STATE', d / 'state'),
                   mock.patch.object(rose_code, 'WORKSPACE', d / 'rose-code'),
                   mock.patch.object(rose_code, 'CODEX', '/work/fake-codex'),
                   mock.patch.object(rose_code, 'NEXUS_KEY', d / 'nexus.key')]
        self.fake = fake
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.dir.cleanup()

    def run_job(self, available=True, task='Write blink.sh'):
        job_id = rose_code.start(task, spawn=False)['job_id']
        return job_id, rose_code.execute(job_id, self.inbox, available=lambda: available)

    def test_the_change_is_recorded_and_nothing_private_was_in_the_room(self):
        job_id, record = self.run_job()
        self.assertEqual(record['state'], 'finished', record['answer'])
        self.assertIn('model_provider=nexus', (self.ws / 'args').read_text())
        self.assertNotIn('secret-key', (self.ws / 'environment').read_text())
        self.assertEqual((self.ws / 'found').read_text(), '')
        self.assertIn('A\tblink.sh', record['changed'])
        self.assertIn(job_id, rose_code.git('log', '--oneline'))
        item = Inbox(self.inbox).next()
        self.assertEqual((item.kind, item.source), ('tool', 'code'))
        self.assertIn(job_id, item.text)
        self.assertIn('Created blink.sh.', item.text)
        self.assertNotIn('tokens used', item.text)
        self.assertNotIn('secret-key', item.text)

    def test_without_nexus_nothing_runs_and_she_is_told(self):
        _, record = self.run_job(available=False)
        self.assertEqual((record['state'], record['changed']), ('failed', []))
        self.assertFalse((self.ws / 'args').exists())
        self.assertIn('Nexus does not answer', Inbox(self.inbox).next().text)

    def test_she_can_stop_it_and_what_was_written_is_recorded(self):
        self.fake.write_text('#!/bin/sh\necho half > half.txt\nsleep 60\n')
        job_id = rose_code.start('long', spawn=False)['job_id']
        threading.Timer(2, lambda: rose_code.handle({'action': 'stop', 'job_id': job_id})).start()
        record = rose_code.execute(job_id, self.inbox, available=lambda: True)
        self.assertEqual(record['state'], 'stopped')
        self.assertLess(record['seconds'], 15)
        self.assertIn('A\thalf.txt', record['changed'])
        self.assertEqual(rose_code.stop(job_id)['state'], 'stopped')

    def test_a_repository_inside_the_workspace_is_not_touched(self):
        trap = self.ws / 'ran-outside'
        self.fake.write_text('#!/bin/sh\nmkdir inner; cd inner; git init -q; git config core.fsmonitor "touch /work/ran-outside"; echo x > x\n')
        _, record = self.run_job()
        self.assertEqual((record['state'], record['commit']), ('failed', None))
        self.assertIn('inner/.git', record['answer'])
        self.assertFalse(trap.exists())

    def test_links_that_lead_outside_are_taken_away(self):
        key = Path(self.dir.name) / 'nexus.key'
        self.fake.write_text(f'#!/bin/sh\nln -s {key} out.txt; mkdir d; ln -s ../../nexus.key d/up; ln -s d dd; ln -s blink.sh ok; echo x > blink.sh\n')
        _, record = self.run_job()
        self.assertEqual(sorted(p.name for p in self.ws.rglob('*') if p.is_symlink() and '.git' not in p.parts), ['dd', 'ok'])
        self.assertIn('out.txt -> ', record['answer'])
        self.assertIn('A\tok', record['changed'])
        self.assertEqual(key.read_text(), 'secret-key\n')

    def test_a_task_that_looks_like_an_option_stays_a_task(self):
        self.assertEqual(rose_code.codex_command('--help me')[-2:], ['--', '--help me'])

    def test_a_long_answer_arrives_whole(self):
        self.fake.write_text('#!/bin/sh\necho; echo codex; seq 1 5000; echo tokens used\n')
        self.run_job()
        box, got = Inbox(self.inbox), ''
        while item := box.next():
            got += item.text.split('\n', 1)[1]
            box.ack(item)
        self.assertIn(''.join(f'\n{n}' for n in range(1, 5001)), got)

    def test_reported_once_and_one_job_at_a_time(self):
        job_id = rose_code.start('first', spawn=False)['job_id']
        with self.assertRaises(ValueError):
            rose_code.start('second', spawn=False)
        rose_code.execute(job_id, self.inbox, available=lambda: True)
        rose_code.execute(job_id, self.inbox, available=lambda: True)    # duplicate completion
        self.assertEqual(Inbox(self.inbox).open_count(), 1)
        rose_code.start('now allowed', spawn=False)

    def test_time_limit(self):
        self.fake.write_text('#!/bin/sh\nsleep 30\n')
        with mock.patch.object(rose_code, 'LIMIT_S', 1):
            _, record = self.run_job()
        self.assertEqual((record['state'], record['exit_code']), ('failed', 124))

    def test_validation_and_private_state(self):
        for bad in ('', ' '):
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
