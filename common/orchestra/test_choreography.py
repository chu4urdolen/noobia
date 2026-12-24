import sys
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from bridge import ChoreographyBridge
from choreography import DeviceLoan


class ChoreographyLoanAndBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.now = 1000.0
        self.iris_stop = self.root / 'iris_disable'
        self.iris = DeviceLoan(
            'Iris',
            self.root / 'iris_state',
            stop_files=(self.iris_stop,),
            max_duration_s=1800,
            clock=lambda: self.now,
        )
        self.lynx = DeviceLoan(
            'Lynx',
            self.root / 'lynx_state',
            max_duration_s=1800,
            clock=lambda: self.now,
        )
        self.mode = {'mode': 'normal'}
        self.delivered, self.lent = [], []
        self.executed = []
        self.bridge = ChoreographyBridge(
            mode_reader=lambda: self.mode,
            deliver_to_rose=lambda text, source: self.delivered.append((source, text)),
            lend_to_rose=lambda item: (self.lent.append((f"{item['from']}/{item['sense']}", item['text'])), (True, 'lent'))[1],
        )
        self.bridge.register(self.iris, lambda tool, args: self.executed.append(('Iris', tool, args)) or {'done': True})
        self.bridge.register(self.lynx, lambda tool, args: self.executed.append(('Lynx', tool, args)) or {'done': True})

    def tearDown(self):
        self.tmp.cleanup()

    def test_unjoined_devices_cannot_pipe_or_be_cued(self):
        self.mode = {'mode': 'choreography'}
        ok, _ = self.bridge.pipe_sense('Iris', 'light', 'lux=42')
        self.assertFalse(ok)
        res = self.bridge.dispatch_cue('Iris', 'iris_led', {'r': 0, 'g': 0, 'b': 255})
        self.assertFalse(res['ok'])
        self.assertEqual(self.delivered, [])
        self.assertEqual(self.executed, [])

    def test_iris_bounds_enforced_and_chosen_stillness_recorded(self):
        # Device-side 30-min cap cannot be exceeded
        with self.assertRaises(ValueError):
            self.iris.grant(duration_s=3600, allowed_senses=['light'], allowed_tools=['iris_led'])

        self.iris.grant(
            duration_s=1800,
            allowed_senses=['light', 'distance', 'sound', 'climate'],
            allowed_tools=['iris_led', 'iris_light', 'iris_say', 'iris_screen_text'],
            chat_only=True,
            stillness_reason='I chose to be still for Rose',
        )
        chat_only, reason = self.iris.is_chat_only()
        self.assertTrue(chat_only)
        self.assertEqual(reason, 'I chose to be still for Rose')

        # Normal mode still blocks piping and cues even when Iris opted in
        ok, _ = self.bridge.pipe_sense('Iris', 'light', 'lux=50')
        self.assertFalse(ok)

        # Enter choreography mode: allowed senses & tools work; camera/journal blocked
        self.mode = {'mode': 'choreography'}
        ok, _ = self.bridge.pipe_sense('Iris', 'light', 'lux=50')
        self.assertTrue(ok)
        self.assertEqual((self.lent, self.delivered), ([('Iris/light', 'lux=50')], []))      # for the moment, not into her inbox
        self.assertTrue(self.bridge.pipe_sense('Iris', 'light', 'lux=51', remember=True)[0])
        self.assertEqual(self.delivered, [('choreography:iris:light', '[Choreography sense from Iris / light] lux=51')])

        ok, _ = self.bridge.pipe_sense('Iris', 'camera', 'frame')
        self.assertFalse(ok)

        res = self.bridge.dispatch_cue('Iris', 'iris_led', {'r': 10, 'g': 20, 'b': 80})
        self.assertTrue(res['ok'])
        self.assertEqual(len(self.executed), 1)

        # Private mind tools and unconsented tools are refused and audited
        bad = self.bridge.dispatch_cue('Iris', 'iris_case_note', {'text': 'nope'})
        self.assertFalse(bad['ok'])
        log = self.iris.read_log()
        events = [row['event'] for row in log]
        self.assertIn('loan_granted', events)
        self.assertIn('cue_accepted', events)
        self.assertIn('cue_refused', events)

    def test_local_stop_and_auto_expiry_revoke_immediately(self):
        self.mode = {'mode': 'choreography'}
        self.iris.grant(duration_s=600, allowed_senses=['light'], allowed_tools=['iris_led'], chat_only=True)

        # Touching Iris's local disable file immediately revokes everything
        self.iris_stop.write_text('stop\n', encoding='utf-8')
        self.assertFalse(self.iris.is_chat_only()[0])
        self.assertFalse(self.bridge.pipe_sense('Iris', 'light', 'lux=10')[0])
        self.assertFalse(self.bridge.dispatch_cue('Iris', 'iris_led', {})['ok'])

        # Clearing local stop lets the unexpired loan resume, then expiry ends it automatically
        self.iris_stop.unlink()
        self.assertTrue(self.bridge.pipe_sense('Iris', 'light', 'lux=11')[0])
        self.now += 601.0
        self.assertFalse(self.iris.is_chat_only()[0])
        self.assertFalse(self.bridge.pipe_sense('Iris', 'light', 'lux=12')[0])
        self.assertFalse(self.bridge.dispatch_cue('Iris', 'iris_led', {})['ok'])

    def test_withdraw_restores_immediately(self):
        self.mode = {'mode': 'choreography'}
        self.iris.grant(duration_s=600, allowed_senses=['sound'], allowed_tools=['iris_say'], chat_only=True)
        self.iris.withdraw('done for tonight')
        self.assertFalse(self.iris.is_chat_only()[0])
        self.assertFalse(self.bridge.pipe_sense('Iris', 'sound', 'chime')[0])
        self.assertFalse(self.bridge.dispatch_cue('Iris', 'iris_say', {'text': 'hi'})['ok'])

    def test_clock_jump_or_hand_edited_expiry_refused(self):
        import json
        self.iris.grant(duration_s=600, allowed_senses=['light'], allowed_tools=['iris_led'])
        data = json.loads(self.iris.loan_path.read_text(encoding='utf-8'))
        data['expires_at'] = self.now + 7200  # exceeds 1800s device cap
        self.iris.loan_path.write_text(json.dumps(data), encoding='utf-8')
        st = self.iris.status()
        self.assertFalse(st['active'])
        self.assertIn('exceeds device cap', st['reason'])

    def test_stale_cues_from_previous_show_discarded(self):
        self.iris.grant(duration_s=1800, allowed_senses=['light'], allowed_tools=['iris_led'])
        self.mode = {'mode': 'choreography', 'started_at': 1050.0}
        self.now = 1060.0
        bridge = ChoreographyBridge(
            mode_reader=lambda: self.mode,
            deliver_to_rose=lambda text, source: self.delivered.append((source, text)),
            clock=lambda: self.now,
        )
        bridge.register(self.iris, lambda tool, args: self.executed.append(('Iris', tool, args)) or {'done': True})

        # Cue from before current show started_at is discarded
        old_show = bridge.process_queued_cue({'id': 'old', 'created_at': 1040.0, 'target': 'iris', 'tool': 'iris_led'})
        self.assertFalse(old_show['ok'])
        self.assertTrue(old_show.get('dropped'))

        # Cue older than max_cue_age_s (60s) is discarded
        self.now = 1200.0
        too_old = bridge.process_queued_cue({'id': 'stale', 'created_at': 1100.0, 'target': 'iris', 'tool': 'iris_led'})
        self.assertFalse(too_old['ok'])
        self.assertTrue(too_old.get('dropped'))

        # Fresh cue in current show runs
        fresh = bridge.process_queued_cue({'id': 'ok', 'created_at': 1195.0, 'target': 'iris', 'tool': 'iris_led'})
        self.assertTrue(fresh['ok'])
        self.assertEqual(len(self.executed), 1)

    def test_bridge_runner_step_and_loan_ctl(self):
        import json
        import subprocess
        from choreography_bridge_service import BridgeRunner, default_loans

        self.assertEqual(default_loans(), [])

        class MockTransport:
            def __init__(self):
                self.mode = {'mode': 'choreography', 'active': True, 'started_at': 1000.0, 'expires_at': 2800.0}
                self.participants_written = None
                self.cues = [
                    {'id': 'c1', 'created_at': 1005.0, 'target': 'iris', 'tool': 'iris_led', 'args': {'r': 1}},
                    ['not-a-dict'],
                ]
                self.senses, self.lent = [], []

            def sync_cycle(self, participants_payload):
                self.participants_written = participants_payload
                out, self.cues = self.cues, []
                return self.mode, out

            def deliver_sense(self, text, source):
                self.senses.append((source, text))
                return True, 'piped'

            def lend_sense(self, item):
                self.lent.append(item)
                return True, 'lent for the moment'

        self.now = 1010.0
        self.iris.grant(duration_s=1800, allowed_senses=['light'], allowed_tools=['iris_led'])
        spool = self.root / 'spool'
        spool.mkdir()
        (spool / '001.json').write_text(json.dumps({'created_at': 1008.0, 'inhabitant': 'Iris', 'sense': 'light', 'summary': 'lux=99', 'remember': True}), encoding='utf-8')
        (spool / '002.json').write_text(json.dumps({'created_at': 1008.0, 'inhabitant': 'Lynx', 'sense': 'light', 'summary': 'lux=12'}), encoding='utf-8')
        (spool / '004.json').write_text(json.dumps({'at': 1008.0, 'from': 'Iris', 'sense': 'light', 'text': 'it got darker'}), encoding='utf-8')
        (spool / '003.json').write_text(json.dumps({'created_at': 900.0, 'inhabitant': 'Iris', 'sense': 'light', 'summary': 'old'}), encoding='utf-8')

        tx = MockTransport()
        ran = []
        runner = BridgeRunner(
            transport=tx,
            loans=[self.iris, self.lynx],
            executors={'iris': lambda tool, args: ran.append((tool, args)) or {'ok': True}},
            sense_spool_dir=spool,
            log_path=self.root / 'bridge.jsonl',
            clock=lambda: self.now,
        )
        res = runner.step()
        self.assertTrue(res['ok'])
        self.assertEqual(res['participants'], {'iris': True, 'lynx': False})
        self.assertEqual(res['cues_processed'], 2)
        self.assertTrue(res['cue_results'][0]['ok'])
        self.assertFalse(res['cue_results'][1]['ok'])
        self.assertEqual(res['senses_piped'], 2)
        self.assertEqual(res['senses_dropped'], 2)
        self.assertEqual(len(tx.senses), 1)                       # only what may be remembered reaches her inbox
        self.assertEqual([(x['from'], x['sense'], x['text']) for x in tx.lent], [('Iris', 'light', 'it got darker')])
        self.assertEqual(tx.lent[0]['expires_at'], 1010.0 + 1800)
        self.assertEqual(tx.senses[0][0], 'choreography:iris:light')
        self.assertIsNotNone(tx.participants_written)

        # CLI smoke test for loan_ctl.py
        cli_dir = self.root / 'cli_loan'
        p1 = subprocess.run(
            [sys.executable, str(HERE / 'loan_ctl.py'), '--inhabitant', 'Iris', '--state-dir', str(cli_dir),
             'grant', '--duration-s', '600', '--senses', 'light,sound', '--tools', 'iris_led'],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(p1.returncode, 0, p1.stderr)
        p2 = subprocess.run(
            [sys.executable, str(HERE / 'loan_ctl.py'), '--inhabitant', 'Iris', '--state-dir', str(cli_dir), 'withdraw'],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(p2.returncode, 0, p2.stderr)
        self.assertFalse(json.loads(p2.stdout)['active'])

    def test_real_remote_scripts_in_temp_home(self):
        import json
        import os
        import subprocess
        import time
        from choreography_bridge_service import DELIVER_SENSE_SCRIPT, SYNC_SCRIPT

        fake_home = self.root / 'fake_syra_home'
        cfg = fake_home / '.config/rose-chat'
        cues = fake_home / '.local/state/noobia/choreography/cues'
        cfg.mkdir(parents=True)
        cues.mkdir(parents=True)
        now = time.time()
        (cfg / 'choreography.json').write_text(
            json.dumps({'mode': 'choreography', 'started_at': now - 10, 'expires_at': now + 600}),
            encoding='utf-8',
        )
        (cues / '001.json').write_text(json.dumps({'id': 'q1', 'target': 'iris', 'tool': 'iris_led'}), encoding='utf-8')

        env = os.environ.copy()
        env['HOME'] = str(fake_home)
        env['ROSE_CHATBOT_DIR'] = str(HERE.parents[1] / 'rose/chatbot')
        env['ROSE_INBOX_PATH'] = str(fake_home / '.local/state/rose-chat/inbox.db')

        # 1. Run real SYNC_SCRIPT
        p = subprocess.run(
            [sys.executable, '-c', SYNC_SCRIPT],
            input=json.dumps({'participants_payload': {'updated_at': now, 'participants': {}}}),
            text=True, capture_output=True, env=env, timeout=10,
        )
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertEqual(out['mode']['mode'], 'choreography')
        self.assertEqual(len(out['cues']), 1)
        self.assertEqual(list(cues.glob('*.json')), [])
        self.assertTrue((fake_home / '.local/state/noobia/choreography/participants.json').is_file())

        # 2. Run real DELIVER_SENSE_SCRIPT with no stop files -> delivered
        p_ok = subprocess.run(
            [sys.executable, '-c', DELIVER_SENSE_SCRIPT],
            input=json.dumps({'text': 'lux=42', 'source': 'choreography:iris:light'}),
            text=True, capture_output=True, env=env, timeout=10,
        )
        self.assertEqual(p_ok.returncode, 0, p_ok.stderr)
        self.assertEqual(json.loads(p_ok.stdout), {'delivered': True, 'reason': 'piped'})

        # 3. With autonomy.disable -> dropped: paused
        (cfg / 'autonomy.disable').write_text('pause\n', encoding='utf-8')
        p_pause = subprocess.run(
            [sys.executable, '-c', DELIVER_SENSE_SCRIPT],
            input=json.dumps({'text': 'lux=43', 'source': 'choreography:iris:light'}),
            text=True, capture_output=True, env=env, timeout=10,
        )
        self.assertEqual(p_pause.returncode, 0, p_pause.stderr)
        self.assertEqual(json.loads(p_pause.stdout), {'delivered': False, 'reason': 'dropped: paused'})
        (cfg / 'autonomy.disable').unlink()

        # 4. With autonomy.rest -> dropped: resting
        (cfg / 'autonomy.rest').write_text('rest\n', encoding='utf-8')
        p_rest = subprocess.run(
            [sys.executable, '-c', DELIVER_SENSE_SCRIPT],
            input=json.dumps({'text': 'lux=44', 'source': 'choreography:iris:light'}),
            text=True, capture_output=True, env=env, timeout=10,
        )
        self.assertEqual(p_rest.returncode, 0, p_rest.stderr)
        self.assertEqual(json.loads(p_rest.stdout), {'delivered': False, 'reason': 'dropped: resting'})


class LendScriptTests(unittest.TestCase):
    def test_a_lent_line_stays_in_memory_and_rest_refuses_it(self):
        import json
        import os
        import subprocess
        import time
        from choreography_bridge_service import LEND_SENSE_SCRIPT
        with tempfile.TemporaryDirectory() as folder:
            home, run = Path(folder, 'home'), Path(folder, 'run')
            (home / '.config/rose-chat').mkdir(parents=True)
            run.mkdir()
            env = {**os.environ, 'HOME': str(home), 'XDG_RUNTIME_DIR': str(run), 'ROSE_CHATBOT_DIR': str(HERE.parents[1] / 'rose/chatbot')}

            def lend():
                done = subprocess.run([sys.executable, '-c', LEND_SENSE_SCRIPT], text=True, capture_output=True, env=env, timeout=10,
                                      input=json.dumps({'from': 'Lynx', 'sense': 'light', 'text': 'it got darker', 'expires_at': time.time() + 60}))
                self.assertEqual(done.returncode, 0, done.stderr)
                return json.loads(done.stdout)['delivered']
            self.assertTrue(lend())
            self.assertTrue((run / 'rose-lent-senses.json').is_file())
            self.assertEqual([p for p in home.rglob('*') if p.is_file()], [])
            (home / '.config/rose-chat/autonomy.rest').write_text('')
            self.assertFalse(lend())


if __name__ == '__main__':
    unittest.main()
