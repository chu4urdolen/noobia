"""Race/order checks using fake SSH, fake scheduler, and fake relay only."""
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
from syra_power import Power


class PowerTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.directory = Path(self.folder.name)
        (self.directory / 'smartplug.json').write_text(json.dumps(
            {'backend': 'tuya', 'powers_syra': True, 'local_key': 'fake-test-only', 'device_id': 'fake'}))
        self.now = 1000
        self.events = []
        self.power = Power(self.directory, clock=lambda: self.now,
            command=lambda command: self.events.append(('command', command)),
            relay=lambda config, action: self.events.append(('relay', action)) or {'on': action == 'on'},
            sleep=lambda seconds: self.events.append(('sleep', seconds)))

    def tearDown(self):
        self.folder.cleanup()

    def test_shutdown_verifies_relay_then_ssh_then_exact_five_minute_timer(self):
        state = self.power.shutdown()
        self.assertEqual(self.events[0], ('relay', 'status'))
        self.assertEqual(self.events[1][1][0], 'ssh')
        self.assertEqual(self.events[1][1][-1], 'sudo -n /usr/bin/systemctl poweroff')
        self.assertEqual(state['cut_at'], 1300)
        self.assertIn('--on-active=300s', self.events[2][1])

    def test_on_revokes_pending_cut_before_relay_and_stale_worker_cannot_cut(self):
        state = self.power.shutdown()
        self.events.clear()
        self.power.on()
        self.assertEqual(self.power.read()['status'], 'cancelled')
        self.assertEqual(self.events[-1], ('relay', 'on'))
        self.now = 1400
        self.assertEqual(self.power.cut(state['generation'])['status'], 'ignored')
        self.assertNotIn(('relay', 'off'), self.events)

    def test_repeated_shutdown_invalidates_first_timer(self):
        first = self.power.shutdown()
        second = self.power.shutdown()
        self.now = 1400
        self.assertNotEqual(first['generation'], second['generation'])
        self.assertEqual(self.power.cut(first['generation'])['status'], 'ignored')
        with patch('syra_power.subprocess.run', return_value=SimpleNamespace(returncode=1, stdout='')):
            self.assertEqual(self.power.cut(second['generation'])['status'], 'completed')
        self.assertEqual(self.events[-1], ('relay', 'off'))

    def test_cannot_cut_early_or_cut_a_machine_back_online(self):
        state = self.power.shutdown()
        self.assertEqual(self.power.cut(state['generation'])['status'], 'ignored')
        self.now = 1300
        with patch('syra_power.subprocess.run', return_value=SimpleNamespace(returncode=0, stdout='')):
            self.assertEqual(self.power.cut(state['generation'])['status'], 'cancelled')
        self.assertNotIn(('relay', 'off'), self.events)

    def test_missing_key_prevents_ssh_shutdown(self):
        (self.directory / 'smartplug.json').write_text(json.dumps(
            {'backend': 'tuya', 'powers_syra': True, 'device_id': 'fake', 'local_key': ''}))
        with self.assertRaisesRegex(RuntimeError, 'local key is missing'):
            self.power.shutdown()
        self.assertFalse(self.events)

    def test_a_machine_answering_on_any_known_address_is_not_cut(self):
        for answering in ('192.168.100.7', '192.168.100.108', '10.9.9.9'):
            with self.subTest(answering):
                state = self.power.shutdown()
                self.now += 300
                def run(command, **_):
                    if command[0] == 'ssh':
                        return SimpleNamespace(returncode=0, stdout='user rose\nhostname 10.9.9.9\n')
                    return SimpleNamespace(returncode=0 if command[-1] == answering else 1)
                with patch('syra_power.subprocess.run', side_effect=run):
                    self.assertEqual(self.power.cut(state['generation'])['status'], 'cancelled')
        self.assertNotIn(('relay', 'off'), self.events)

    def test_wake_switches_on_only_when_off_and_never_off(self):
        self.assertEqual(self.power.wake()['status'], 'switched_on')
        self.assertEqual(self.events, [('relay', 'status'), ('relay', 'on')])
        self.events.clear()
        self.power.relay = lambda config, action: self.events.append(('relay', action)) or {'on': True}
        self.assertEqual(self.power.wake()['status'], 'already_on')
        self.assertEqual(self.events, [('relay', 'status')])

    def test_wake_keeps_trying_while_the_plug_is_silent_then_says_so(self):
        def relay(config, action):
            self.events.append(('relay', action))
            if len(self.events) < 5:
                raise RuntimeError('no answer')
            return {'on': False}
        self.power.relay = relay
        self.assertEqual(self.power.wake()['attempts'], 3)
        self.power.relay = lambda config, action: (_ for _ in ()).throw(RuntimeError('no answer'))
        with self.assertRaisesRegex(RuntimeError, r'in 2 attempts \(no answer\)'):
            self.power.wake(attempts=2)

    def test_wake_respects_the_opt_out(self):
        (self.directory / 'syra-wake-off').touch()
        self.assertEqual(self.power.wake()['status'], 'skipped')
        self.assertFalse(self.events)

    def test_wake_without_credentials_stops_at_once_and_changes_nothing(self):
        with patch('syra_power.BOOT_ID', 'previous'):
            pending = self.power.shutdown()
        self.events.clear()
        self.now += 1
        (self.directory / 'smartplug.json').write_text(json.dumps(
            {'backend': 'tuya', 'powers_syra': True, 'device_id': 'fake', 'local_key': ''}))
        with self.assertRaisesRegex(RuntimeError, 'local key is missing'):
            self.power.wake()
        (self.directory / 'smartplug.json').unlink()
        with self.assertRaisesRegex(RuntimeError, 'missing or unreadable'):
            self.power.wake()
        self.assertFalse(self.events)
        self.assertEqual(self.power.read(), pending)

    def test_wake_respects_shutdown_before_service_start_even_if_clock_advances(self):
        pending = self.power.shutdown()
        self.now += 10
        self.events.clear()
        self.assertEqual(self.power.wake()['status'], 'skipped')
        self.assertEqual(self.power.read(), pending)
        del pending['boot_id']
        self.power.write(pending)
        self.assertEqual(self.power.wake()['status'], 'skipped')
        self.assertFalse(self.events)
        self.power.cancel()
        self.assertEqual(self.power.wake()['status'], 'switched_on')

    def test_wake_waits_for_status_before_revoking_and_reports_revocation_after_retry(self):
        with patch('syra_power.BOOT_ID', 'previous'):
            pending = self.power.shutdown()
        with patch.object(self.power, 'relay', side_effect=RuntimeError('offline')):
            with self.assertRaisesRegex(RuntimeError, 'offline'):
                self.power.wake(attempts=1)
        self.assertEqual(self.power.read(), pending)
        with patch.object(self.power, 'relay', side_effect=[
                {'on': False}, RuntimeError('lost reply'), {'on': True}]):
            result = self.power.wake(attempts=2)
        self.assertTrue(result['pending_shutdown_revoked'])
        self.assertEqual(result['attempts'], 2)

    def test_wake_revokes_an_old_cut_but_a_newer_shutdown_wins(self):
        with patch('syra_power.BOOT_ID', 'previous'):
            old = self.power.shutdown()
        self.now += 10
        self.assertTrue(self.power.wake()['pending_shutdown_revoked'])
        self.now = old['cut_at'] + 1
        self.assertEqual(self.power.cut(old['generation'])['status'], 'ignored')
        self.power.relay = lambda config, action: (_ for _ in ()).throw(RuntimeError('no answer'))
        def shutdown_meanwhile(_):
            self.now += 1
            self.power.relay = lambda config, action: self.events.append(('relay', action)) or {'on': True}
            self.power.shutdown()
        self.power.sleep = shutdown_meanwhile
        self.assertEqual(self.power.wake()['status'], 'skipped')
        self.assertEqual(self.power.read()['status'], 'pending')
        self.assertNotIn(('relay', 'on'), self.events[-3:])

    def test_concurrent_turn_on_and_timer_worker_cannot_reintroduce_a_cut(self):
        import threading
        state = self.power.shutdown()
        self.now = 1400
        entered = threading.Event()
        release = threading.Event()
        results = []
        original = self.power.relay
        def relay(config, action):
            if action == 'on':
                entered.set()
                self.assertTrue(release.wait(2))
            return original(config, action)
        self.power.relay = relay
        on = threading.Thread(target=self.power.on)
        on.start()
        self.assertTrue(entered.wait(2))
        worker = threading.Thread(target=lambda: results.append(self.power.cut(state['generation'])))
        worker.start()
        release.set()
        on.join(2)
        worker.join(2)
        self.assertFalse(on.is_alive())
        self.assertFalse(worker.is_alive())
        self.assertEqual(results[0]['status'], 'ignored')
        self.assertNotIn(('relay', 'off'), self.events)


if __name__ == '__main__':
    unittest.main()
