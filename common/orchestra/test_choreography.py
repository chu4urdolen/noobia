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
        self.delivered = []
        self.executed = []
        self.bridge = ChoreographyBridge(
            mode_reader=lambda: self.mode,
            deliver_to_rose=lambda text, source: self.delivered.append((source, text)),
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
        self.assertEqual(len(self.delivered), 1)
        self.assertEqual(self.delivered[0][0], 'choreography:iris:light')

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


if __name__ == '__main__':
    unittest.main()
