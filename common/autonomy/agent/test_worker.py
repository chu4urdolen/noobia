"""The common worker (worker.py) with Lynx's settings: her worker's tests, ported (H4b)."""
import hashlib
import hmac
import json
import multiprocessing
import os
from pathlib import Path
import signal
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(HERE))
from jobqueue import JobQueue, QueueError  # noqa: E402
import worker  # noqa: E402

NEXUS = "http://nexus.test:8080/v1"
LYNX = json.loads((NOOBIA / "lynx/autonomy/noob-agent.json").read_text())["agent"]["worker"]


def lynx_settings(**over):
    s = worker.WorkerSettings(name="lynx", user_env=LYNX["user_env"], timeout_s=LYNX["timeout_s"],
                              thought_file=Path("/nonexistent/thought.txt"), reply_url="http://aigel.test/api/v1/agent_response",
                              reply_key=Path("/nonexistent/aigel.key"),
                              backends=[{"tier": "nexus", "base_url": NEXUS, "key_path": "/nonexistent/nexus.key"},
                                        {"tier": "cloud", "base_url": "https://api.openai.com/v1", "key_path": "/nonexistent/openai.key"}])
    for k, v in over.items():
        setattr(s, k, v)
    return s


def with_agent(agent, **over):
    return lynx_settings(command=["/usr/bin/python3", str(agent), "--stdin"], **over)


def run_stoppable_job(queue_root, agent, job):
    """Run the real worker handler in an isolated test process."""
    signal.signal(signal.SIGTERM, worker.stop)
    worker.use(with_agent(agent))
    worker.run_job(JobQueue(queue_root), job[0], job[1])


class WorkerTest(unittest.TestCase):
    def setUp(self):
        worker.use(lynx_settings())

    def test_lynx_settings_come_from_her_noob_json(self):
        self.assertEqual(LYNX["command"], ["/usr/bin/python3", "/usr/local/bin/lynx-agent", "--stdin"])
        self.assertEqual(LYNX["ready"]["min_battery_percent"], 15)

    def _ready(self, rules, battery=80, battery_mC=33000, current=-200, soc=50000, issues=()):
        state = {"issues": list(issues), "thermal": {"max_mC": soc},
                 "battery": {"capacity_percent": battery, "temperature_mC": battery_mC, "current_mA_signed": current}}
        worker.use(lynx_settings(ready=rules, power_mode=Path("/nonexistent")))
        with patch.object(worker.subprocess, "run") as run:
            run.return_value.stdout = json.dumps(state)
            return worker.ready()

    def test_ready_applies_toms_limits_for_lynx(self):
        rules = LYNX["ready"]
        self.assertNotIn("skip_if", rules)  # the guard switch does not turn these limits off
        self.assertTrue(self._ready(rules))
        self.assertTrue(self._ready(rules, issues=["wifi_unavailable", "service_lynx-health"]))
        for at_limit, still_fine in (({"battery": 14}, {"battery": 15}), ({"battery_mC": 45000}, {"battery_mC": 44999}),
                                     ({"soc": 65000}, {"soc": 64999})):
            with self.subTest(at_limit):
                self.assertFalse(self._ready(rules, **at_limit))
                self.assertTrue(self._ready(rules, **still_fine))
        self.assertFalse(self._ready(rules, battery=None))  # an unreadable gauge is not a good one

    def test_ready_blocks_on_issues_unless_told_otherwise(self):
        rules = {"command": ["status"], "min_battery_percent": 25, "charging_mA": 100, "enough_battery_percent": 40}
        self.assertTrue(self._ready(rules))
        self.assertFalse(self._ready(rules, issues=["wifi_unavailable"]))
        self.assertFalse(self._ready(rules, battery=30, current=-200))
        self.assertTrue(self._ready(rules, battery=30, current=200))

    def test_agent_response_uses_existing_host_key(self):
        with tempfile.TemporaryDirectory() as directory:
            key = Path(directory) / 'aigel.key'
            key.write_text('test-secret\n')
            body = b'{"host":"lynx","text":"hello"}'
            headers = worker.agent_response_headers(body, key)
            self.assertEqual(headers['X-Noobia-Signature'],
                             hmac.new(b'test-secret', body, hashlib.sha256).hexdigest())
            key.write_text('')
            with self.assertRaises(ValueError):
                worker.agent_response_headers(body, key)

    def test_completed_reply_survives_network_failure_and_retries_once(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            queue = JobQueue(root / 'jobs')
            job_id = queue.create_job('a question')
            queue.claim_next()
            queue.finish(job_id, True, 'a private answer', reply_pending=True)
            self.assertEqual(queue.pending_replies(), [(job_id, 'a private answer')])
            with patch.object(worker.urllib.request, 'urlopen',
                              side_effect=URLError('offline')), \
                 patch.object(worker, 'agent_response_headers', return_value={}):
                worker.deliver_replies(queue)
            self.assertEqual(queue.pending_replies(), [(job_id, 'a private answer')])
            # lynx-tidy can expire .done after two days; the outbox survives.
            (queue.root / (job_id + '.done')).unlink()
            self.assertEqual(queue.pending_replies(), [(job_id, 'a private answer')])

            class Accepted:
                status = 200
                def __enter__(self):
                    return self
                def __exit__(self, *_):
                    return False

            with patch.object(worker.urllib.request, 'urlopen',
                              return_value=Accepted()) as send, \
                 patch.object(worker, 'agent_response_headers', return_value={}):
                worker.deliver_replies(JobQueue(root / 'jobs'))
                self.assertEqual(send.call_count, 1)
                worker.deliver_replies(queue)
                self.assertEqual(send.call_count, 1)
            self.assertEqual(queue.pending_replies(), [])

    def test_bad_reply_is_quarantined_without_blocking_later_replies(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = JobQueue(Path(directory) / 'jobs')
            (queue.root / ('0' * 32 + '.reply')).write_text('{broken')
            job_id = queue.create_job('next')
            queue.claim_next()
            queue.finish(job_id, True, 'next answer', reply_pending=True)
            with self.assertRaisesRegex(Exception, 'malformed reply quarantined'):
                queue.pending_replies()
            self.assertTrue((queue.root / ('0' * 32 + '.reply.bad')).is_file())
            self.assertEqual(queue.pending_replies(), [(job_id, 'next answer')])

    def test_reply_retries_are_bounded_then_quarantined(self):
        # G11: the outbox has a bound; past it the reply is quarantined with its history,
        # the one-shot alert fires, and the later replies are not held hostage.
        with tempfile.TemporaryDirectory() as directory:
            queue = JobQueue(Path(directory) / 'jobs')
            stuck, free = 'f' * 32, 'a' * 32
            for job_id, text in ((free, 'first answer'), (stuck, 'stuck answer')):
                queue.create_job('question', job_id=job_id)
                queue.claim_next()
                queue.finish(job_id, True, text, reply_pending=True)

            class Accepted:
                status = 200
                def __enter__(self):
                    return self
                def __exit__(self, *_):
                    return False

            def send(req, **kw):
                if b'stuck answer' in req.data:
                    raise URLError('offline')
                return Accepted()

            worker.use(lynx_settings(max_reply_retries=3))
            with patch.object(worker.urllib.request, 'urlopen', side_effect=send), \
                 patch.object(worker, 'agent_response_headers', return_value={}):
                worker.deliver_replies(queue)  # cycle 1: free delivered, stuck attempt 1
                self.assertEqual(queue.reply_attempts(stuck), 1)
                worker.deliver_replies(queue)  # cycle 2: stuck attempt 2
                worker.deliver_replies(queue)  # cycle 3: stuck at the cap -> quarantined
            dead = json.loads((queue.root / (stuck + '.reply.dead')).read_text())
            self.assertEqual(dead['text'], 'stuck answer')
            self.assertEqual(dead['attempts'], 3)
            self.assertEqual(dead['last_reason'], 'URLError')
            self.assertIn('exhausted_ns', dead)
            self.assertFalse((queue.root / (stuck + '.reply')).exists())
            self.assertEqual(queue.pending_replies(), [])  # nothing left pending, nothing dropped

    def test_reply_attempt_ledger_is_durable_and_quarantine_inspectable(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = JobQueue(Path(directory) / 'jobs')
            job_id = queue.create_job('a question')
            queue.claim_next()
            queue.finish(job_id, True, 'an answer', reply_pending=True)
            self.assertEqual(queue.reply_attempts(job_id), 0)
            self.assertEqual(queue.note_reply_attempt(job_id, 'URLError'), 1)
            self.assertEqual(queue.reply_attempts(job_id), 1)
            self.assertEqual(queue.pending_replies(), [(job_id, 'an answer')])  # still deliverable
            with self.assertRaisesRegex(QueueError, 'not queued'):
                queue.note_reply_attempt('0' * 32, 'URLError')
            with self.assertRaisesRegex(QueueError, 'not queued'):
                queue.quarantine_reply('0' * 32, 'URLError')
            queue.quarantine_reply(job_id, 'HTTPError')
            dead = json.loads((queue.root / (job_id + '.reply.dead')).read_text())
            self.assertEqual((dead['attempts'], dead['last_reason']), (2, 'HTTPError'))
            self.assertIn('exhausted_ns', dead)
            self.assertFalse((queue.root / (job_id + '.reply')).exists())
            self.assertEqual(queue.pending_replies(), [])

    def test_reply_bookkeeping_failure_does_not_crash_the_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = JobQueue(Path(directory) / 'jobs')
            job_id = queue.create_job('a question')
            queue.claim_next()
            queue.finish(job_id, True, 'an answer', reply_pending=True)
            worker.use(lynx_settings(max_reply_retries=3))
            with patch.object(worker.urllib.request, 'urlopen', side_effect=URLError('offline')), \
                 patch.object(worker, 'agent_response_headers', return_value={}), \
                 patch.object(queue, 'reply_attempts', side_effect=OSError('spool full')), \
                 patch.object(queue, 'note_reply_attempt', side_effect=OSError('spool full')):
                worker.deliver_replies(queue)  # must not raise
            self.assertEqual(queue.pending_replies(), [(job_id, 'an answer')])  # still there
            self.assertFalse((queue.root / (job_id + '.reply.dead')).exists())

    def test_missing_agent_executable_finishes_job_without_crashing(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = JobQueue(Path(directory) / 'jobs')
            job_id = queue.create_job('safe prompt')
            with patch.object(worker.subprocess, 'Popen',
                              side_effect=FileNotFoundError):
                worker.run_job(queue, *queue.claim_next())
            self.assertEqual(queue.status(job_id),
                             {'status': 'finished', 'ok': False})
            self.assertIn('Agent executable unavailable',
                          (queue.root / (job_id + '.done')).read_text())

    def test_inference_gate_waits_for_nexus_without_cloud_key(self):
        with patch.object(worker.urllib.request, 'urlopen',
                          side_effect=URLError('offline')), \
             patch.object(worker, 'read_key', side_effect=FileNotFoundError):
            self.assertFalse(worker.inference_ready())

    def test_inference_gate_does_not_fallback_on_nexus_error(self):
        with patch.object(worker.urllib.request, 'urlopen',
                          side_effect=HTTPError(NEXUS, 503, 'unavailable', {}, None)), \
             patch.object(worker, 'read_key') as key:
            self.assertFalse(worker.inference_ready())
            key.assert_not_called()

    def test_g1_nexus_down_with_readable_cloud_key_stays_closed_by_default(self):
        # G1 consent gate: allow_cloud_fallback defaults to False, so a readable key file
        # alone does NOT open the gate.
        with patch.object(worker.urllib.request, 'urlopen', side_effect=URLError('offline')), \
             patch.object(worker, 'read_key', return_value='sk-test'):
            self.assertFalse(worker.inference_ready())

    def test_g1_nexus_down_with_allow_gate_and_readable_key_opens_the_gate(self):
        # With allow_cloud_fallback=True and a readable key, the gate opens when Nexus is unreachable.
        worker.use(lynx_settings(allow_cloud_fallback=True))
        with patch.object(worker.urllib.request, 'urlopen', side_effect=URLError('offline')), \
             patch.object(worker, 'read_key', return_value='sk-test'):
            self.assertTrue(worker.inference_ready())

    def test_g1_daily_token_limit_closes_cloud_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            usage = Path(directory) / 'cloud_usage.json'
            today = worker.time.strftime('%Y-%m-%d', worker.time.gmtime())
            usage.write_text(json.dumps({'date': today, 'tokens': 5000, 'calls': 3}))
            worker.use(lynx_settings(allow_cloud_fallback=True, cloud_daily_token_limit=5000,
                                     cloud_usage_file=usage))
            with patch.object(worker.urllib.request, 'urlopen', side_effect=URLError('offline')), \
                 patch.object(worker, 'read_key', return_value='sk-test'):
                self.assertFalse(worker.inference_ready())

    def test_g1_openai_limit_still_allows_deepseek_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            usage = Path(directory) / 'cloud_usage.json'
            today = worker.time.strftime('%Y-%m-%d', worker.time.gmtime())
            usage.write_text(json.dumps({
                'date': today, 'tokens': 5000, 'calls': 3,
                'by_provider': {'openai': {'tokens': 5000, 'calls': 3}},
            }))
            backends = [
                {'name': 'nexus-brain', 'tier': 'nexus', 'base_url': NEXUS, 'key_path': '/nonexistent/nexus.key'},
                {'name': 'openai', 'tier': 'cloud', 'base_url': 'https://api.openai.com/v1',
                 'key_path': '/nonexistent/openai.key', 'daily_token_limit': 5000},
                {'name': 'deepseek', 'tier': 'cloud', 'base_url': 'https://api.deepseek.com/v1',
                 'key_path': '/nonexistent/deepseek.key'},
            ]
            worker.use(lynx_settings(allow_cloud_fallback=True, backends=backends, cloud_usage_file=usage))
            with patch.object(worker.urllib.request, 'urlopen', side_effect=URLError('offline')), \
                 patch.object(worker, 'read_key', return_value='sk-test'):
                self.assertTrue(worker.inference_ready())

    def test_g1_gpu_ticket_timeout_reports_timeout_and_emits_bounded_signal(self):
        with tempfile.TemporaryDirectory() as directory:
            view = Path(directory) / 'messages'
            worker.use(lynx_settings(allow_cloud_fallback=True, gpu_ticket_timeout_s=25.0, view_log=view))
            with patch.object(worker.urllib.request, 'urlopen', side_effect=TimeoutError('timed out')), \
                 patch.object(worker, 'read_key', return_value='sk-test'):
                tid, base, key, status = worker.take_gpu_ticket_status()
                self.assertEqual((tid, status), (None, 'timeout'))
            worker._LAST_CLOUD_SENSE_AT = 0.0
            worker.emit_cloud_fallback_signal('gpu_ticket_timeout', now=1000.0)
            worker.emit_cloud_fallback_signal('gpu_ticket_timeout', now=1010.0)  # rate-limited
            lines = view.read_text().splitlines()
            self.assertEqual(len(lines), 1)
            self.assertIn('cloud_fallback_fired: reason=gpu_ticket_timeout', lines[0])

    def test_g1_nexus_down_with_invalid_cloud_key_still_waits(self):
        # A cloud key that fails validation keeps the fallback dormant even when allowed.
        worker.use(lynx_settings(allow_cloud_fallback=True))
        with patch.object(worker.urllib.request, 'urlopen', side_effect=URLError('offline')), \
             patch.object(worker, 'read_key', side_effect=RuntimeError('Invalid inference credential')):
            self.assertFalse(worker.inference_ready())

    def test_prompt_is_piped_to_child_and_result_is_private(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            agent = root / 'fake_agent.py'
            agent.write_text('import sys\nassert sys.argv == [sys.argv[0], "--stdin"]\n'
                             'assert sys.stdin.read() == "private prompt"\n'
                             'print("agent ready")\n')
            queue = JobQueue(root / 'jobs')
            job_id = queue.create_job('private prompt')
            claim = queue.claim_next()
            self.assertEqual(claim[0], job_id)
            worker.use(with_agent(agent))
            worker.run_job(queue, *claim)
            self.assertEqual(queue.status(job_id), {'status': 'finished', 'ok': True})
            self.assertEqual((queue.root / (job_id + '.done')).stat().st_mode & 0o777, 0o600)
            self.assertIn('agent ready', (queue.root / (job_id + '.done')).read_text())

    def test_stop_interrupts_running_child_and_records_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            child_pid = root / 'child.pid'
            agent = root / 'slow_agent.py'
            agent.write_text('import os, pathlib, time\n'
                             f'pathlib.Path({str(child_pid)!r}).write_text(str(os.getpid()))\n'
                             'time.sleep(30)\n')
            queue = JobQueue(root / 'jobs')
            job_id = queue.create_job('stop this fake task')
            job = queue.claim_next()
            process = multiprocessing.get_context('fork').Process(
                target=run_stoppable_job, args=(queue.root, agent, job))
            process.start()
            try:
                deadline = time.monotonic() + 5
                while not child_pid.exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue(child_pid.exists(), 'fake agent did not start')
                os.kill(process.pid, signal.SIGTERM)
                process.join(5)
                self.assertFalse(process.is_alive(), 'worker did not stop promptly')
                self.assertEqual(process.exitcode, 0)
                self.assertEqual(queue.status(job_id),
                                 {'status': 'finished', 'ok': False})
                self.assertIn('Agent stopped',
                              (queue.root / (job_id + '.done')).read_text())
                with self.assertRaises(ProcessLookupError):
                    os.kill(int(child_pid.read_text()), 0)
            finally:
                if process.is_alive():
                    process.kill()
                    process.join(2)


    def test_thought_not_duplicated_when_tool_already_wrote_thought(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            thought_file = root / 'thought.txt'
            thought_file.write_text("Existing thought\n")
            agent = root / 'tool_agent.py'
            agent.write_text(f'import pathlib\n'
                             f'pathlib.Path({str(thought_file)!r}).open("a").write("Spoken aloud\\n")\n'
                             f'print("Assistant final summary")\n')
            queue = JobQueue(root / 'jobs')
            job_id = queue.create_job('test prompt')
            worker.use(with_agent(agent, thought_file=thought_file))
            with patch.object(worker.urllib.request, 'urlopen'):
                worker.run_job(queue, *queue.claim_next())
            # Thought file should have "Spoken aloud" and NOT "Assistant final summary"
            content = thought_file.read_text()
            self.assertIn("Spoken aloud", content)
            self.assertNotIn("Assistant final summary", content)

    def test_silent_thought_appended_and_sanitized(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            thought_file = root / 'thought.txt'
            agent = root / 'silent_agent.py'
            agent.write_text('print("Silent thought — feeling good! 💙")\n')
            queue = JobQueue(root / 'jobs')
            job_id = queue.create_job('test prompt')
            worker.use(with_agent(agent, thought_file=thought_file))
            with patch.object(worker.urllib.request, 'urlopen'):
                worker.run_job(queue, *queue.claim_next())
            content = thought_file.read_text().strip()
            self.assertEqual(content, "Silent thought, feeling good!")



    def test_lynx_worker_retry_policy_is_explicit(self):
        self.assertEqual(LYNX["max_job_retries"], 2)
        self.assertEqual(LYNX["retry_delay_s"], 30)

    def test_lynx_worker_reply_policy_is_explicit(self):
        self.assertEqual(LYNX["max_reply_retries"], 200)

    def test_replies_follow_the_aigel_switch(self):
        # 2026-12-07: Aigel was paused, but every reply was still queued for her (1603 waiting, 8 dead).
        class FakeNoob:
            name = "lynx"
            def __init__(self, autonomy):
                self.config = {"autonomy": autonomy, "keys": {"aigel": "/nonexistent/aigel.key"}}
            def brain_backends(self, private=False):
                return []
            def url(self, service):
                return "http://aigel.test"
        on = "http://aigel.test/api/v1/agent_response"
        self.assertEqual(worker.WorkerSettings.from_noob(FakeNoob({})).reply_url, on)
        self.assertEqual(worker.WorkerSettings.from_noob(FakeNoob({"aigel_enabled": True})).reply_url, on)
        off = worker.WorkerSettings.from_noob(FakeNoob({"aigel_enabled": False}))
        self.assertIsNone(off.reply_url)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            agent = root / 'agent.py'
            agent.write_text('print("hello")\n')
            queue = JobQueue(root / 'jobs')
            old = queue.create_job('before the switch')
            queue.claim_next()
            queue.finish(old, True, 'kept', reply_pending=True)
            job_id = queue.create_job('after the switch')
            worker.use(with_agent(agent, reply_url=off.reply_url))
            worker.run_job(queue, *queue.claim_next())
            with patch.object(worker.urllib.request, 'urlopen') as send:
                worker.deliver_replies(queue)
            send.assert_not_called()
            self.assertEqual(queue.status(job_id), {'status': 'finished', 'ok': True})
            self.assertEqual([p.stem for p in queue.root.glob('*.reply')], [old])
            self.assertEqual(queue.reply_attempts(old), 0)

    def test_timeout_retries_bounded_then_hard_fails(self):
        # G3: a timeout is requeued, not a verdict; only after the cap is it a hard failure.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            agent = root / 'slow_agent.py'
            agent.write_text('import time\ntime.sleep(30)\n')
            queue = JobQueue(root / 'jobs')
            job_id = queue.create_job('the GPU is busy, my turn is slow')
            worker.use(with_agent(agent, timeout_s=0.5, retry_delay_s=0, max_job_retries=2))
            for attempt in (1, 2):
                worker.run_job(queue, *queue.claim_next())
                self.assertEqual(queue.status(job_id), {'status': 'pending'})
                self.assertEqual(queue.attempts(job_id), attempt)
            worker.run_job(queue, *queue.claim_next())
            self.assertEqual(queue.status(job_id), {'status': 'finished', 'ok': False})
            self.assertIn('timed out after 2 retries',
                          (queue.root / (job_id + '.done')).read_text())

    def test_timeout_retry_recovers_when_inference_frees_up(self):
        # the live case (b3f05947): first turn times out on a busy GPU, the retry succeeds.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / 'gpu_free'
            agent = root / 'flaky_agent.py'
            agent.write_text('import pathlib, sys, time\n'
                             f'if not pathlib.Path({str(marker)!r}).exists():\n'
                             f'    pathlib.Path({str(marker)!r}).touch()\n'
                             f'    time.sleep(30)\n'
                             f'sys.stdout.write("made it")\n')
            queue = JobQueue(root / 'jobs')
            job_id = queue.create_job('council message')
            worker.use(with_agent(agent, timeout_s=0.5, retry_delay_s=0))
            worker.run_job(queue, *queue.claim_next())
            self.assertEqual(queue.status(job_id), {'status': 'pending'})
            worker.run_job(queue, *queue.claim_next())
            self.assertEqual(queue.status(job_id), {'status': 'finished', 'ok': True})
            self.assertIn('made it', (queue.root / (job_id + '.done')).read_text())

    def test_retry_delay_doubles_per_attempt(self):
        # Backoff: delay doubles per attempt, and the job is genuinely unclaimable until it passes.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            agent = root / 'slow_agent.py'
            agent.write_text('import time\ntime.sleep(30)\n')
            queue = JobQueue(root / 'jobs')
            job_id = queue.create_job('slow turn')
            worker.use(with_agent(agent, timeout_s=0.5, retry_delay_s=0.1, max_job_retries=2))
            delays = []
            real_retry = queue.retry
            with patch.object(queue, 'retry',
                              side_effect=lambda jid, d: delays.append(d) or real_retry(jid, d)):
                worker.run_job(queue, *queue.claim_next())
                self.assertIsNone(queue.claim_next(), 'job must be unclaimable during its backoff')
                time.sleep(0.15)
                worker.run_job(queue, *queue.claim_next())
                time.sleep(0.25)
                worker.run_job(queue, *queue.claim_next())
            self.assertEqual(delays, [0.1, 0.2])
            self.assertEqual(queue.status(job_id), {'status': 'finished', 'ok': False})

    def test_merge_sense_promotes_heard_speech_and_trims_oldest_background(self):
        from jobqueue import merge_sense_prompts
        merged = merge_sense_prompts([
            'SENSE: Spectrum alert: new SSID: A1. It is too dark.',
            'SENSE: Spectrum alert: gone SSID: A1. You heard someone say: "Hey Lynx, how are you?".',
        ])
        self.assertTrue(merged.startswith('SENSE: You heard someone say: "Hey Lynx, how are you?".'))
        self.assertIn('Spectrum alert: new SSID: A1.', merged)

        # Under a tight byte cap, oldest background chatter is dropped before heard speech.
        tight = merge_sense_prompts([
            'SENSE: Old background alert one that is quite long. Another old alert two.',
            'SENSE: You heard someone say: "Please draw a sun".',
        ], max_bytes=80)
        self.assertIn('You heard someone say: "Please draw a sun"', tight)
        self.assertNotIn('Old background alert one', tight)

    def test_claim_next_prioritizes_chat_and_coalesces_accumulated_senses(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = JobQueue(Path(directory) / 'jobs')
            s1 = queue.create_job('SENSE: Spectrum alert: new SSID: Foo.', event_ids=['e1'])
            s2 = queue.create_job('SENSE: Spectrum alert: new SSID: Bar.', event_ids=['e2'])
            c1 = queue.create_job('CHAT: Tom says hi')

            # CHAT jumps ahead of accumulated background SENSE jobs.
            claimed_id, claimed_prompt = queue.claim_next()
            self.assertEqual(claimed_id, c1)
            self.assertEqual(claimed_prompt, 'CHAT: Tom says hi')
            queue.finish(c1, True, 'hi')

            # Next claim coalesces s1 + s2 into ONE turn with both event_ids.
            sid, sprompt = queue.claim_next()
            self.assertEqual(sid, s1)
            self.assertIn('Spectrum alert: new SSID: Foo.', sprompt)
            self.assertIn('Spectrum alert: new SSID: Bar.', sprompt)
            self.assertEqual(queue.get_event_ids(sid), ['e1', 'e2'])
            self.assertIsNone(queue.claim_next())

    def test_claim_next_serves_heard_speech_fifo_with_chat(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = JobQueue(Path(directory) / 'jobs')
            s1 = queue.create_job('SENSE: Spectrum alert: new SSID: Foo.', event_ids=['e1'])
            time.sleep(0.01)
            v1 = queue.create_job('SENSE: You heard someone say: "Hello Lynx".', event_ids=['e2'])
            time.sleep(0.01)
            c1 = queue.create_job('CHAT: Banshee: hi')

            # Live heard speech arrived before later CHAT, so it runs first (coalescing s1 with speech first).
            claimed_id, claimed_prompt = queue.claim_next()
            self.assertEqual(claimed_id, v1)
            self.assertTrue(claimed_prompt.startswith('SENSE: You heard someone say: "Hello Lynx".'))
            self.assertIn('Spectrum alert: new SSID: Foo.', claimed_prompt)
            self.assertEqual(queue.get_event_ids(claimed_id), ['e1', 'e2'])
            queue.finish(claimed_id, True, 'hi')

            # CHAT runs next.
            self.assertEqual(queue.claim_next(), (c1, 'CHAT: Banshee: hi'))

    def test_drain_pending_sense_absorbs_new_senses_and_preserves_chat(self):
        with tempfile.TemporaryDirectory() as directory:
            queue = JobQueue(Path(directory) / 'jobs')
            running_id = queue.create_job('SENSE: Initial look.', event_ids=['e0'])
            self.assertEqual(queue.claim_next()[0], running_id)

            # While running_id is executing a slow tool, new senses + a CHAT arrive.
            queue.create_job('SENSE: Spectrum alert: new SSID: A1.', event_ids=['e1'])
            queue.create_job('SENSE: You heard someone say: "Hey Lynx!".', event_ids=['e2'])
            chat_id = queue.create_job('CHAT: direct message')

            merged, eids = queue.drain_pending_sense(into_job_id=running_id)
            self.assertIsNotNone(merged)
            self.assertTrue(merged.startswith('SENSE: You heard someone say: "Hey Lynx!".'))
            self.assertIn('Spectrum alert: new SSID: A1.', merged)
            self.assertEqual(eids, ['e1', 'e2'])
            self.assertEqual(queue.get_event_ids(running_id), ['e0', 'e1', 'e2'])
            # CHAT was preserved untouched; no SENSE jobs remain pending.
            self.assertEqual(queue.claim_next(), (chat_id, 'CHAT: direct message'))
            self.assertIsNone(queue.claim_next())

    # -- Council #3 (#1204): a job that failed must not ack the events that woke it ----

    def _event_store(self, root):
        import sys
        sys.path.insert(0, str(NOOBIA / "common" / "autonomy"))
        from events import EventStore
        return EventStore(Path(root) / "events.db", noob_name="bench")

    def test_failed_job_does_not_ack_events(self):
        # #1204: ok=False must not ack; the event stays durably unacked (automatic replay is a separate deferred change - NA-14).
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            agent = root / "failing_agent.py"
            agent.write_text('import sys\nsys.stderr.write("boom")\nsys.exit(1)\n')
            store = self._event_store(root)
            eid = store.capture("NOOBIA P1 bench failure test bench=1", origin="bench").event_id
            store.mark_delivered([eid], batch_id="batch-1")
            worker.use(with_agent(agent, events_db=root / "events.db"))
            queue = JobQueue(root / "jobs")
            queue.create_job("a question", event_ids=[eid])
            worker.run_job(queue, *queue.claim_next())
            counts = self._event_store(root).count_by_state()
            self.assertNotIn("acked", counts)
            self.assertEqual(counts.get("delivered"), 1)

    def _unreachable(self, root, **over):
        agent = root / "agent.py"
        agent.write_text('import sys\nsys.stderr.write("Inference service unavailable\\n")\nsys.exit(1)\n')
        worker.use(with_agent(agent, action_ledger=root / "ledger.db", events_db=root / "events.db",
                              **{"retry_delay_s": 0, **over}))
        return JobQueue(root / "jobs")

    def test_message_survives_a_short_network_drop(self):
        # Iris, 2026-12-21: her link was gone for 3 s, all providers failed, the message was lost.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            queue = self._unreachable(root)
            job = queue.create_job("Gwyn: a letter for you")
            worker.run_job(queue, *queue.claim_next())
            self.assertTrue((root / "jobs" / f"{job}.pending").exists())
            (root / "agent.py").write_text('import sys\nprint("read: " + sys.stdin.read())\n')
            worker.run_job(queue, *queue.claim_next())
            done = json.loads((root / "jobs" / f"{job}.done").read_text())
            self.assertTrue(done["ok"])
            self.assertIn("Gwyn: a letter for you", done["text"])

    def test_unreachable_retries_are_bounded(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            queue = self._unreachable(root, max_unreachable_retries=2)
            job = queue.create_job("hello")
            for _ in range(3):
                worker.run_job(queue, *queue.claim_next())
            self.assertFalse(json.loads((root / "jobs" / f"{job}.done").read_text())["ok"])

    def test_unreachable_after_a_tool_is_never_repeated(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            queue = self._unreachable(root)
            job = queue.create_job("say hello aloud")
            with patch.object(worker, "get_action_ledger") as ledger:
                ledger.return_value.has_any_dispatch.return_value = True
                worker.run_job(queue, *queue.claim_next())
            self.assertTrue((root / "jobs" / f"{job}.done").exists())

    def test_unreachable_sense_job_is_left_to_the_event_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            queue = self._unreachable(root)
            store = self._event_store(root)
            eid = store.capture("NOOBIA P1 bench drop test bench=1", origin="bench").event_id
            store.mark_delivered([eid], batch_id="batch-1")
            job = queue.create_job("SENSE", event_ids=[eid])
            worker.run_job(queue, *queue.claim_next())
            self.assertTrue((root / "jobs" / f"{job}.done").exists())

    def test_successful_job_still_acks_events(self):
        # The existing success path (NA-14: captured -> delivered -> acked) must hold.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            agent = root / "ok_agent.py"
            agent.write_text('import sys\nsys.stdin.read()\nprint("all good")\n')
            store = self._event_store(root)
            eid = store.capture("NOOBIA P1 bench success test bench=1", origin="bench").event_id
            store.mark_delivered([eid], batch_id="batch-1")
            worker.use(with_agent(agent, events_db=root / "events.db"))
            queue = JobQueue(root / "jobs")
            queue.create_job("a question", event_ids=[eid])
            worker.run_job(queue, *queue.claim_next())
            self.assertEqual(self._event_store(root).count_by_state().get("acked"), 1)

    def test_poison_event_gives_up_visibly_after_bounded_failures(self):
        # Gwyn/Lynx, Council #3: an event that keeps failing gets a bounded attempt
        # count, then a visible 'gave_up' mark - never a silent ack. Automatic
        # replay is a separate deferred change; this test drives the failures by
        # manually creating the jobs.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            agent = root / "failing_agent.py"
            agent.write_text('import sys\nsys.exit(1)\n')
            store = self._event_store(root)
            eid = store.capture("NOOBIA P1 bench poison test bench=1", origin="bench").event_id
            store.mark_delivered([eid], batch_id="batch-1")
            worker.use(with_agent(agent, events_db=root / "events.db", max_event_attempts=2))
            queue = JobQueue(root / "jobs")
            for n in (1, 2):  # two manually created jobs carrying the same durably-unacked event (replay is deferred)
                queue.create_job(f"question {n}", event_ids=[eid])
                worker.run_job(queue, *queue.claim_next())
            fresh = self._event_store(root)
            counts = fresh.count_by_state()
            self.assertNotIn("acked", counts)
            self.assertEqual(counts.get("gave_up"), 1)  # visible, auditable, terminal
            self.assertEqual(fresh.get_pending(), [])   # gave_up is terminal, so it no longer appears as pending (captured/delivered)

    def test_timeout_hard_fail_records_event_failure_without_ack(self):
        # The timeout path already requeues with a bound (G3); at the cap it hard-fails.
        # It must share the event failure bound (Gwyn, Council #3), not ack either way.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            agent = root / "slow_agent.py"
            agent.write_text('import time\ntime.sleep(10)\n')
            store = self._event_store(root)
            eid = store.capture("NOOBIA P1 bench timeout test bench=1", origin="bench").event_id
            store.mark_delivered([eid], batch_id="batch-1")
            worker.use(with_agent(agent, events_db=root / "events.db", timeout_s=1, max_job_retries=0))
            queue = JobQueue(root / "jobs")
            queue.create_job("a question", event_ids=[eid])
            worker.run_job(queue, *queue.claim_next())
            counts = self._event_store(root).count_by_state()
            self.assertNotIn("acked", counts)
            self.assertEqual(counts.get("delivered"), 1)  # counted once; stays durably unacked (automatic replay is deferred)

    def test_gave_up_is_terminal_stale_success_cannot_ack(self):
        # #1204 (Aria HOLD 2): a 'gave_up' event is terminal - a later stale success
        # must not ack it (Aria reproduced it as: gave_up -> acked via a stale success).
        worker.stopping = False
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            failing = root / "failing_agent.py"
            failing.write_text('import sys\nsys.exit(1)\n')
            store = self._event_store(root)
            eid = store.capture("NOOBIA P1 bench terminal test bench=1", origin="bench").event_id
            store.mark_delivered([eid], batch_id="batch-1")
            # drive the event to 'gave_up' with two bounded failures (cap = 2)
            worker.use(with_agent(failing, events_db=root / "events.db", max_event_attempts=2))
            queue = JobQueue(root / "jobs")
            for n in (1, 2):
                queue.create_job(f"fail {n}", event_ids=[eid])
                worker.run_job(queue, *queue.claim_next())
            self.assertEqual(self._event_store(root).count_by_state().get("gave_up"), 1)
            # now a later SUCCESSFUL job carries the same (stale) event id
            ok = root / "ok_agent.py"
            ok.write_text('import sys\nsys.stdin.read()\nprint("all good")\n')
            worker.use(with_agent(ok, events_db=root / "events.db", max_event_attempts=2))
            queue2 = JobQueue(root / "jobs")
            queue2.create_job("stale success", event_ids=[eid])
            worker.run_job(queue2, *queue2.claim_next())
            counts = self._event_store(root).count_by_state()
            self.assertEqual(counts.get("gave_up"), 1)   # still gave_up
            self.assertNotIn("acked", counts)            # never resurrected by a stale success

    def test_executable_unavailable_is_counted_not_acked(self):
        # #1204 (Aria HOLD 3a): a Popen failure ("executable unavailable") used to
        # return without counting, so repeated failures bypassed the cap. It now
        # counts; at the cap the event is visibly 'gave_up', never acked.
        worker.stopping = False
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            missing = root / "no_such_binary"  # Popen raises FileNotFoundError -> except branch
            worker.use(lynx_settings(command=[str(missing)],
                                     events_db=root / "events.db", max_event_attempts=2))
            store = self._event_store(root)
            eid = store.capture("NOOBIA P1 bench exe test bench=1", origin="bench").event_id
            store.mark_delivered([eid], batch_id="batch-1")
            queue = JobQueue(root / "jobs")
            for n in (1, 2):  # two jobs, same event, both fail to spawn
                queue.create_job(f"question {n}", event_ids=[eid])
                worker.run_job(queue, *queue.claim_next())
            counts = self._event_store(root).count_by_state()
            self.assertNotIn("acked", counts)
            self.assertEqual(counts.get("gave_up"), 1)

    def test_timeout_during_planned_stop_is_not_counted(self):
        # #1204 (Aria HOLD 3b): a timeout during a planned stop is not a failure,
        # so it must not count against the event (consistent with the main path).
        import sqlite3
        import threading
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            slow = root / "slow_agent.py"
            slow.write_text('import time\ntime.sleep(10)\n')
            store = self._event_store(root)
            eid = store.capture("NOOBIA P1 bench stop-timeout bench=1", origin="bench").event_id
            store.mark_delivered([eid], batch_id="batch-1")
            worker.use(lynx_settings(command=["/usr/bin/python3", str(slow), "--stdin"],
                                     events_db=root / "events.db",
                                     timeout_s=1, max_job_retries=0, max_event_attempts=3))
            queue = JobQueue(root / "jobs")
            queue.create_job("a question", event_ids=[eid])
            worker.stopping = False
            try:
                def run():
                    worker.run_job(queue, *queue.claim_next())
                t = threading.Thread(target=run, daemon=True)
                t.start()
                time.sleep(0.4)          # let her start, then plan a graceful stop
                worker.stopping = True
                t.join(timeout=5)
            finally:
                worker.stopping = False
            counts = self._event_store(root).count_by_state()
            self.assertNotIn("acked", counts)
            self.assertNotIn("gave_up", counts)
            self.assertEqual(counts.get("delivered"), 1)  # still delivered, not counted
            conn = sqlite3.connect(str(root / "events.db"))
            attempts = conn.execute("SELECT attempts FROM events WHERE event_id = ?", (eid,)).fetchone()[0]
            conn.close()
            self.assertEqual(attempts, 0)  # the planned stop was not counted as a failure

if __name__ == '__main__':
    unittest.main()
