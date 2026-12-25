"""Read-only meter tests with a simulated clock and no network."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import syra_meter as meter


class MeterTests(unittest.TestCase):
    def setUp(self):
        self.config = dict(device_id='test', local_key='private', host='test.invalid')
        self.device = Mock(spec=['set_version', 'set_socketTimeout', 'set_socketRetryLimit',
                                 'set_socketPersistent', 'status', 'updatedps', 'close'])
        self.device.status.return_value = {'dps': {'1': True, '22': 900}}
        self.device.updatedps.return_value = {'dps': {'21': 67, '22': 71, '23': 2285, '99': 'private'}}
        tuya = Mock()
        tuya.OutletDevice.return_value = self.device
        self.tuya = tuya
        self.enterContext(patch.dict(sys.modules, tinytuya=tuya))

    def test_only_refresh_and_status(self):
        self.assertEqual(meter.sample(self.config), dict(on=True, dp21=67, dp22=71, dp23=2285,
                                                         refreshed=['21', '22', '23']))
        self.device.updatedps.assert_called_once_with([21, 22, 23])
        self.device.close.assert_called_once()

    def test_partial_and_empty_refresh_label_snapshot_values(self):
        self.device.status.return_value = {'dps': {'1': True, '21': 74, '22': 90, '23': 2260}}
        self.device.updatedps.return_value = {'dps': {'21': 65, '22': 72}}
        self.assertEqual(meter.sample(self.config), dict(on=True, dp21=65, dp22=72, dp23=2260,
                                                         refreshed=['21', '22']))
        self.device.updatedps.return_value = None
        self.assertEqual(meter.sample(self.config), dict(on=True, dp21=74, dp22=90, dp23=2260, refreshed=[]))

    def test_missing_or_malformed_values(self):
        for value in (None, {}, {'Err': 'private'}, {'dps': {'22': 1, '23': 2}},
                      {'dps': {'21': 1, '22': False, '23': 2}}, {'dps': {'21': 1, '22': -1, '23': 2}}):
            self.device.updatedps.return_value = value
            self.assertEqual(meter.sample(self.config), {'error': 'reading unavailable'})

    def test_unknown_relay_and_lost_connection(self):
        self.device.status.side_effect = [{'dps': {'1': 1}}, TimeoutError('private')]
        for _ in range(2):
            self.assertEqual(meter.sample(self.config), {'error': 'reading unavailable'})
        self.assertEqual(self.device.updatedps.call_count, 2)
        self.assertEqual(self.device.close.call_count, 2)

    def test_moved_address_is_read_only(self):
        self.device.status.side_effect = [None, {'dps': {'1': True}}]
        self.tuya.find_device.return_value = {'ip': 'new.invalid'}
        power = Mock()
        power.plug_config.return_value = self.config
        with patch.object(meter, 'Power', return_value=power), patch.object(sys, 'argv', ['meter', 'read']), \
                patch.object(meter.os, 'uname', return_value=Mock(nodename='Nexus')), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(meter.main(), 0)
        self.assertEqual(json.loads(out.getvalue())['dp22'], 71)
        self.assertEqual(self.config['host'], 'test.invalid')
        self.tuya.OutletDevice.assert_called_with('test', 'new.invalid', 'private')
        power.write.assert_not_called()

    def test_watch_does_not_change_controller_or_hold(self):
        with tempfile.TemporaryDirectory() as tmp:
            power = meter.Power(Path(tmp))
            power.asleep('Rose', 'rest')
            original = power.state_file.read_bytes()
            power.plug_config = Mock(return_value=self.config)
            with patch.object(meter, 'Power', return_value=power), patch.object(sys, 'argv', ['meter', 'watch']), \
                    patch.object(meter.os, 'uname', return_value=Mock(nodename='Nexus')), \
                    patch.object(meter, 'ARM_SECONDS', 0), redirect_stdout(io.StringIO()):
                self.assertEqual(meter.main(), 1)
            self.assertEqual(power.state_file.read_bytes(), original)
            trace, = (Path(tmp) / 'syra-meter').glob('*.jsonl')
            self.assertEqual(trace.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(trace.read_text())['event'], 'no_new_goodnight')


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.rows = []
        self.record = dict(status='unverified', at=100, kind='goodnight', boot_id=meter.BOOT_ID, by='Tom')
        self.enterContext(patch.object(meter.time, 'monotonic', lambda: self.now))
        self.enterContext(patch.object(meter.time, 'sleep', self.advance))
        self.enterContext(patch.object(meter, 'sample', return_value={'dp22': 0}))

    def advance(self, seconds):
        self.now += seconds

    def trace(self, state):
        power = Mock(spec=['read'])
        power.read.side_effect = state
        return meter.watch(power, {}, self.rows.append, previous=99)

    def test_baseline_then_full_window_under_hold(self):
        def state():
            if self.now < 4:
                return dict(self.record, status='pending')
            return dict(status='asleep', last_shutdown=self.record)

        self.assertTrue(self.trace(state))
        self.assertEqual(self.rows[2], dict(event='ssh_accept_seen', elapsed_s=4, requested_at=100))
        self.assertEqual([r['elapsed_s'] for r in self.rows if 'dp22' in r], list(range(0, 184, 2)))
        self.assertEqual(self.rows[-1], dict(event='window_ended'))

    def test_real_controller_record_with_simulated_ssh(self):
        with tempfile.TemporaryDirectory() as tmp:
            power = meter.Power(Path(tmp), command=Mock(), clock=lambda: 123)
            power.asleep('Rose', 'rest')
            previous = meter.goodnight(power.read())
            power.shutdown('goodnight', 'Tom')
            before = power.state_file.read_bytes()
            self.assertTrue(meter.watch(power, {}, self.rows.append, previous))
            self.assertEqual(self.rows[0]['requested_at'], 123)
            self.assertEqual(power.state_file.read_bytes(), before)
            self.assertFalse(power.eligible(power.read()))

    def test_no_trigger_on_old_failed_or_other_stop(self):
        for change in (dict(status='pending'), dict(boot_id='old'), dict(status='failed'), dict(kind='safety'),
                       dict(kind='maintenance'), dict(by=''), dict(at=True)):
            self.assertIsNone(meter.goodnight(dict(self.record, **change)))
        self.assertFalse(self.trace(lambda: dict(self.record, at=99)))
        self.assertEqual(self.now, 300)
        self.assertEqual(self.rows[-1], dict(event='no_new_goodnight'))

    def test_cancel_stops_trace(self):
        self.assertFalse(self.trace(lambda: self.record if self.now < 3 else dict(status='cancelled')))
        self.assertEqual(self.rows[-1], dict(event='request_changed'))
