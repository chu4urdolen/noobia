"""rose_job: start now, the result reaches Rose's inbox later, exactly once."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROSE = HERE.parent
sys.path[:0] = [str(HERE), str(ROSE / 'chatbot')]
import rose_jobs  # noqa: E402
from inbox import Inbox  # noqa: E402


class JobTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        d = Path(self.dir.name)
        self.inbox_path = d / 'inbox.db'
        patcher = mock.patch.object(rose_jobs, 'STATE', d / 'jobs')
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.dir.cleanup()

    def jobs(self, **fns):
        return mock.patch.dict(rose_jobs.JOBS, fns, clear=True)

    def test_start_returns_at_once_and_result_arrives_as_a_tool_item(self):
        with self.jobs(net_check=lambda: 'all reachable'):
            started = rose_jobs.handle({'action': 'start', 'job': 'net_check'}, spawn=False)
            self.assertEqual(started['state'], 'running')
            rose_jobs.execute(started['job_id'], self.inbox_path)
        item = Inbox(self.inbox_path).next()
        self.assertEqual((item.kind, item.source), ('tool', 'job'))
        self.assertIn(started['job_id'], item.text)
        self.assertIn('all reachable', item.text)
        status = rose_jobs.handle({'action': 'status', 'job_id': started['job_id']})
        self.assertEqual(status['state'], 'finished')
        self.assertTrue(status['reported'])

    def test_a_finished_job_is_never_reported_twice(self):
        with self.jobs(net_check=lambda: 'ok'):
            job_id = rose_jobs.start('net_check', spawn=False)['job_id']
            rose_jobs.execute(job_id, self.inbox_path)
            rose_jobs.execute(job_id, self.inbox_path)        # duplicate completion
        self.assertEqual(Inbox(self.inbox_path).open_count(), 1)

    def test_failure_is_a_result_too(self):
        def broken():
            raise OSError('no network')
        with self.jobs(net_check=broken):
            job_id = rose_jobs.start('net_check', spawn=False)['job_id']
            record = rose_jobs.execute(job_id, self.inbox_path)
        self.assertEqual(record['state'], 'failed')
        self.assertIn('no network', Inbox(self.inbox_path).next().text)

    def test_time_limit(self):
        with self.jobs(net_check=lambda: time.sleep(5) or 'late'), mock.patch.object(rose_jobs, 'LIMIT_S', 1):
            job_id = rose_jobs.start('net_check', spawn=False)['job_id']
            record = rose_jobs.execute(job_id, self.inbox_path)
        self.assertEqual(record['state'], 'failed')
        self.assertIn('limit', record['output'])

    def test_bounds_and_validation(self):
        with self.jobs(net_check=lambda: 'ok'):
            for _ in range(rose_jobs.MAX_RUNNING):
                rose_jobs.start('net_check', spawn=False)
            with self.assertRaises(ValueError):
                rose_jobs.start('net_check', spawn=False)
            with self.assertRaises(ValueError):
                rose_jobs.start('reboot', spawn=False)
        for bad in ('../../etc/passwd', 'x', None, 'job-' + 'a' * 70):
            with self.assertRaises(ValueError):
                rose_jobs.path_of(bad)

    def test_private_state(self):
        with self.jobs(net_check=lambda: 'ok'):
            job_id = rose_jobs.start('net_check', spawn=False)['job_id']
        self.assertEqual(os.stat(rose_jobs.path_of(job_id)).st_mode & 0o777, 0o600)

    def test_detached_process_end_to_end(self):
        env = {'ROSE_JOBS_DIR': str(rose_jobs.STATE),
               'XDG_STATE_HOME': str(Path(self.dir.name) / 'state')}
        with mock.patch.dict(os.environ, env):
            # A real detached child running the real disk_check.
            job_id = rose_jobs.start('disk_check')['job_id']
            for _ in range(120):
                if json.loads(rose_jobs.path_of(job_id).read_text()).get('reported'):
                    break
                time.sleep(0.5)
        inbox = Inbox(Path(self.dir.name) / 'state/rose-chat/inbox.db')
        item = inbox.next()
        self.assertIn(job_id, item.text)
        self.assertIn('GiB free', item.text)


class RegistryTests(unittest.TestCase):
    def test_discovered_by_the_chatbot(self):
        from core import Tools
        definition = next(d for d in Tools(ROSE / 'calls').definitions() if d['name'] == 'rose_job')
        self.assertTrue(definition['strict'])
        self.assertIn('net_check', definition['description'])


if __name__ == '__main__':
    unittest.main()
