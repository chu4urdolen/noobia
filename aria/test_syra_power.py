"""Offline policy tests. No real network, SSH, notifications or hardware."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import smartplug
import syra_power
from syra_power import BOOT_ID, OPT_OUT, Power

PREVIOUS = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'


class PowerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.config = dict(backend='tuya', powers_syra=True, local_key='fake-test-only',
                           device_id='fake', host='test.invalid', version='3.5')
        self.path = self.directory / 'smartplug.json'
        self.path.write_text(json.dumps(self.config))
        self.events = []
        self.power = Power(self.directory, clock=lambda: 1000,
                           command=lambda cmd: self.events.append(cmd[0]),
                           relay=self.relay, sleep=lambda seconds: self.events.append('sleep'))
        self.goodnight = dict(status='completed', kind='goodnight', boot_id=PREVIOUS,
                              by='Rose', halt_verified=True, off_verified=True, device_id='fake')

    def relay(self, config, action):
        self.events.append(action)
        self.assertIn(action, ('status', 'on'))
        return {'on': action == 'on'}

    def test_idle_legacy_and_incomplete_records_stay_quiet(self):
        self.assertEqual(self.power.wake()['status'], 'skipped')
        for status in ('pending', 'cancelled', 'failed', 'unverified', 'unknown', 'manual_on'):
            self.power.write(dict(self.goodnight, status=status))
            self.assertEqual(self.power.wake()['status'], 'skipped')
        self.power.write(dict(status='completed', boot_id=PREVIOUS))
        self.assertEqual(self.power.wake()['status'], 'skipped')
        for field in self.goodnight:
            state = self.goodnight.copy()
            del state[field]
            self.assertFalse(self.power.eligible(state) and state.get('device_id') == 'fake')
        self.assertEqual(self.events, [])

    def test_maintenance_fault_safety_and_sleep_never_wake(self):
        for kind in ('maintenance', 'fault', 'safety', 'sleep', 'unknown'):
            self.power.write(dict(self.goodnight, kind=kind))
            self.assertEqual(self.power.wake()['status'], 'skipped')
        self.assertEqual(self.events, [])

    def test_corrupt_state_blocks_wake(self):
        self.power.state_file.write_text('{')
        with self.assertRaises(ValueError):
            self.power.wake()
        self.assertEqual(self.events, [])

    def test_proof_requires_an_earlier_boot_and_real_booleans(self):
        for change in (dict(boot_id=BOOT_ID), dict(boot_id='bad'), dict(by=' '),
                       dict(halt_verified=1), dict(off_verified='true')):
            self.power.write(dict(self.goodnight, **change))
            self.assertEqual(self.power.wake()['status'], 'skipped')
        self.power.write(dict(self.goodnight, device_id='other'))
        with self.assertRaises(RuntimeError):
            self.power.wake()
        self.assertEqual(self.events, [])

    def test_persistent_hold_allows_emergency_stop_and_survives_it(self):
        self.power.write(self.goodnight)
        hold = self.power.asleep('Rose', 'quiet morning')
        with patch('syra_power.BOOT_ID', PREVIOUS):
            self.assertEqual(self.power.cancel(), hold)
            result = self.power.shutdown('safety', 'Tom')
            self.assertEqual(self.power.wake()['status'], 'skipped')
            self.assertEqual(self.power.read(), dict(hold, last_shutdown=result))
            self.assertEqual(result['by'], 'Tom')
            self.assertEqual(result['kind'], 'safety')
        self.assertEqual(self.events, ['ssh'])
        self.power.on()
        self.assertEqual(self.power.read()['status'], 'manual_on')
        self.assertEqual(self.events, ['ssh', 'status', 'on'])

    def test_failed_emergency_stop_does_not_clear_hold(self):
        self.power.asleep('Rose', 'quiet morning')
        self.power.command = Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            self.power.shutdown('safety', 'Tom')
        self.assertEqual(self.power.read()['status'], 'asleep')
        self.assertEqual(self.power.read()['last_shutdown']['status'], 'failed')
        self.assertEqual(self.power.wake()['status'], 'skipped')
        self.assertEqual(self.events, [])

    def test_failed_manual_on_preserves_hold(self):
        hold = self.power.asleep('Rose', 'quiet morning')
        for response in (None, 1, False):
            with patch.object(self.power, 'relay', return_value={'on': response}):
                with self.assertRaises(RuntimeError):
                    self.power.on()
                self.assertEqual(self.power.read(), hold)

    def test_legacy_marker_survives_until_confirmed_on(self):
        marker = self.directory / OPT_OUT
        marker.touch()
        self.power.write(self.goodnight)
        self.assertEqual(self.power.wake()['status'], 'skipped')
        self.assertEqual(self.events, [])
        with patch.object(self.power, 'relay', return_value={'on': True}) as relay:
            self.power.on()
            relay.assert_called_once_with(self.config, 'status')
        self.assertFalse(marker.exists())

    def test_cancel_revokes_goodnight(self):
        self.power.write(self.goodnight)
        self.power.cancel()
        self.assertEqual(self.power.wake()['status'], 'skipped')
        self.assertEqual(self.events, [])

    def test_old_worker_cannot_cut_even_long_after_deadline(self):
        self.power.write(dict(status='pending', generation='old', cut_at=1))
        self.assertEqual(self.power.cut('wrong')['status'], 'ignored')
        self.assertEqual(self.power.cut('old')['status'], 'blocked')
        self.assertEqual(self.power.wake()['status'], 'skipped')
        self.assertEqual(self.events, [])

    def test_explicit_shutdown_leaves_power_connected_and_unverified(self):
        for kind in ('goodnight', 'sleep', 'maintenance', 'safety'):
            self.events.clear()
            self.power.relay = lambda cfg, action: self.events.append(action) or {'on': True}
            state = self.power.shutdown(kind, 'Rose')
            self.assertEqual(state['kind'], kind)
            self.assertEqual(state['status'], 'unverified')
            with patch('syra_power.BOOT_ID', PREVIOUS):
                self.assertEqual(self.power.wake()['status'], 'skipped')
            self.assertEqual(self.events, ['ssh'])

    def test_missing_key_or_plug_does_not_block_ssh(self):
        self.power.write(self.goodnight)
        self.path.write_text(json.dumps(dict(self.config, local_key='')))
        self.power.relay = Mock(side_effect=AssertionError('shutdown must never touch a plug'))
        for kind in ('maintenance', 'safety'):
            result = self.power.shutdown(kind, 'Tom')
            self.assertEqual(result['relay'], 'unknown')
            self.assertEqual(self.power.read()['status'], 'unverified')
            self.assertEqual(self.power.wake()['status'], 'skipped')
            self.path.unlink(missing_ok=True)
        self.power.relay.assert_not_called()
        self.assertEqual(self.events, ['ssh', 'ssh'])

    def test_failed_ssh_leaves_no_wake_permission(self):
        self.power.write(self.goodnight)
        self.power.relay = Mock(return_value={'on': True})
        self.power.command = Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            self.power.shutdown('goodnight', 'Rose')
        self.assertEqual(self.power.wake()['status'], 'skipped')
        self.power.relay.assert_not_called()

    def test_wake_consumes_verified_goodnight_exactly_once(self):
        self.power.write(self.goodnight)
        self.assertEqual(self.power.wake()['status'], 'switched_on')
        self.assertEqual(self.power.wake()['status'], 'skipped')
        self.assertEqual(self.events, ['status', 'on'])

    def test_already_on_never_cycles_or_rearms(self):
        self.power.write(self.goodnight)
        self.power.relay = Mock(return_value={'on': True})
        self.assertEqual(self.power.wake()['status'], 'already_on')
        self.assertEqual(self.power.wake()['status'], 'skipped')
        self.power.relay.assert_called_once_with(self.config, 'status')

    def test_lost_on_reply_cannot_repeat_write(self):
        self.power.write(self.goodnight)
        def lost_reply(config, action):
            self.events.append(action)
            if action == 'on':
                self.assertFalse(self.power.eligible(self.power.read()))
                raise TimeoutError
            return {'on': False}
        self.power.relay = lost_reply
        with self.assertRaises(TimeoutError):
            self.power.wake()
        self.assertEqual(self.power.wake()['status'], 'skipped')
        self.assertEqual(self.events, ['status', 'on'])

    def test_only_status_can_retry(self):
        self.power.write(self.goodnight)
        self.power.relay = Mock(side_effect=[TimeoutError(), {'on': False}, {'on': True}])
        self.assertEqual(self.power.wake()['attempts'], 2)
        self.assertEqual([call.args[1] for call in self.power.relay.call_args_list], ['status', 'status', 'on'])

    def test_exhausted_status_reads_block_future_boot(self):
        self.power.write(self.goodnight)
        self.power.relay = Mock(return_value={'on': None})
        with self.assertRaises(RuntimeError):
            self.power.wake(attempts=2)
        self.assertEqual(self.power.wake()['status'], 'skipped')
        self.assertEqual(self.power.relay.call_count, 2)

    def test_hold_during_wifi_wait_wins(self):
        self.power.write(self.goodnight)
        self.power.relay = Mock(side_effect=TimeoutError)
        self.power.sleep = lambda seconds: self.power.asleep('Rose', 'stay asleep')
        self.assertEqual(self.power.wake()['status'], 'skipped')
        self.power.relay.assert_called_once_with(self.config, 'status')

    def test_routine_skip_is_quiet_but_uncertain_shutdown_reports_to_tom(self):
        with patch.object(syra_power, 'Power', return_value=self.power), patch('sys.stdout'), \
                patch.object(syra_power, 'tell_tom') as notice, patch('syra_power.os.uname') as uname:
            uname.return_value.nodename = 'Nexus'
            with patch.object(sys, 'argv', ['syra-power', 'wake']):
                syra_power.main()
            notice.assert_not_called()
            self.power.asleep('Rose', 'quiet morning')
            with patch.object(sys, 'argv', ['syra-power', 'shutdown', '--kind', 'safety', '--by', 'Tom']):
                syra_power.main()
            notice.assert_called_once_with(self.power.read()['last_shutdown']['reason'])
            self.assertEqual(self.events, ['ssh'])

    def test_generic_relay_refuses_off_toggle_unknown_before_network(self):
        for action in ('off', 'toggle', 'unexpected'):
            for fn in (smartplug.tuya_control, smartplug.shelly_control):
                with self.assertRaises(RuntimeError):
                    fn(self.config, action)
            with self.assertRaises(RuntimeError):
                asyncio.run(smartplug.kasa_control(self.config, action))
        smartplug.check_power_action({}, 'off')

    def test_other_plug_can_turn_on_but_relabelled_copy_is_refused(self):
        other = self.directory / 'other.json'
        with patch.object(smartplug, 'DEFAULT_CONFIG', self.path), patch('sys.stderr'), \
                patch('sys.stdout'), patch.object(smartplug, 'tuya_control', return_value={'on': True}) as relay, \
                patch.object(sys, 'argv', ['plug', 'on', '--config', str(other)]):
            other.write_text(json.dumps(dict(self.config, powers_syra=False)))
            with self.assertRaises(SystemExit):
                asyncio.run(smartplug.main())
            relay.assert_not_called()
            distinct = dict(self.config, device_id='other', host='other.invalid', powers_syra=False)
            other.write_text(json.dumps(distinct))
            asyncio.run(smartplug.main())
            relay.assert_called_once_with(distinct, 'on')

    def test_legacy_override_cannot_force_cut(self):
        with patch.object(sys, 'argv', ['plug', 'off', '--allow-power-cut']), patch('sys.stderr'):
            with self.assertRaises(SystemExit):
                asyncio.run(smartplug.main())

    def test_tuya_uses_one_send_with_retries_disabled(self):
        library = Mock()
        device = library.OutletDevice.return_value
        device.status.side_effect = [{'dps': {'1': False}}, {'dps': {'1': True}}]
        def check(value, switch):
            self.assertIs(value, True)
            device.set_socketRetryLimit.assert_called_with(0)
        device.set_status.side_effect = check
        with patch.dict(sys.modules, tinytuya=library), patch.object(smartplug, 'located', side_effect=lambda config: config):
            self.assertTrue(smartplug.tuya_control(self.config, 'on')['on'])
        device.set_status.assert_called_once_with(True, 1)


class FindingThePlugTests(unittest.TestCase):
    """The router may give the plug a new address; it is known by its ID and its key (Tom, 24 December 2026)."""
    def look(self, at, found):
        from unittest.mock import MagicMock
        library = MagicMock()
        devices = []

        def device(_, host, __):
            made = MagicMock(host=host)
            made.status.return_value = {'dps': {'1': True}} if host == at else {'Error': 'unreachable'}
            devices.append(made)
            return made
        library.OutletDevice.side_effect = device
        library.find_device.return_value = {'ip': found}
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'plug.json'
        path.write_text(json.dumps({'device_id': 'ours', 'host': 'old', 'local_key': 'k', 'powers_syra': True}))
        try:
            with patch.dict(sys.modules, tinytuya=library):
                return smartplug.located(json.loads(path.read_text()), path), json.loads(path.read_text()), library
        finally:
            self.assertFalse(any(d.set_status.called or d.turn_on.called or d.turn_off.called for d in devices))
            self.kept = json.loads(path.read_text())

    def test_at_its_known_address_nothing_is_searched_or_written(self):
        config, kept, library = self.look('old', 'new')
        self.assertEqual((config['host'], kept['host']), ('old', 'old'))
        library.find_device.assert_not_called()

    def test_a_new_address_is_found_checked_and_kept(self):
        config, kept, _ = self.look('new', 'new')
        self.assertEqual((config['host'], kept['host'], kept['powers_syra'], kept['local_key']), ('new', 'new', True, 'k'))

    def test_something_else_with_its_name_is_refused(self):
        for found in (None, 'stranger'):
            with self.assertRaises(RuntimeError):
                self.look('nowhere', found)
            self.assertEqual(self.kept['host'], 'old')


if __name__ == '__main__':
    unittest.main()
