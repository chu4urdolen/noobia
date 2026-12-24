import os
from pathlib import Path
import struct
import tempfile
import unittest

import jbl_link
from jbl_link import JBL, Link


class Bluez:
    def __init__(self):
        self.state = {('hci1', None, 'Powered'): True, ('hci1', None, 'Pairable'): True, ('hci1', JBL, 'Connected'): True, ('hci0', None, 'Powered'): False}
        self.calls, self.answer, self.others, self.removed = [], 'Host is down', [], []

    def strangers(self, adapter, address):
        assert (adapter, address) == ('hci1', JBL)
        return self.others

    def remove(self, adapter, path):
        self.removed.append((adapter, path))
        self.others.remove(path)

    def get(self, *key):
        return self.state.get(key)

    def set(self, adapter, key, value):
        self.state[adapter, None, key] = value

    def call(self, *what):
        self.calls.append(what)
        return self.answer


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.bluez, self.ran, self.now, self.there, self.freed = Bluez(), [], 0, ('99', .45), []
        self.link = Link(self.bluez, sink=lambda: self.there, run=lambda *c: self.ran.append(c), clock=lambda: self.now,
                         adapters=lambda: ('hci1', ['hci0']), unblock=self.freed.append)

    def test_the_usb_adapter_is_for_everything_else(self):
        self.assertEqual(self.link.step(), '')
        self.assertEqual(self.freed, ['hci0'])
        self.assertTrue(self.bluez.state['hci0', None, 'Powered'])
        self.assertFalse(self.bluez.state['hci1', None, 'Pairable'])
        self.assertEqual((self.bluez.calls, self.ran), ([], []))            # a JBL that is there is left alone

    def test_it_is_called_back_for_audio_only_and_keeps_its_volume(self):
        self.link.step()
        self.bluez.state['hci1', JBL, 'Connected'] = False
        self.assertEqual(self.link.step(), 'the JBL is away')
        self.link.step()
        self.assertEqual(self.bluez.calls, [])
        for _ in range(200):
            self.now += 3
            self.link.step()
        self.assertTrue(8 <= len(self.bluez.calls) <= 15)                   # patient, never a storm
        self.assertEqual(set(self.bluez.calls), {('hci1', JBL, jbl_link.A2DP_SINK)})
        self.bluez.state['hci1', JBL, 'Connected'], self.there = True, ('120', .19)
        self.assertEqual(self.link.step(), 'the JBL is back')
        self.assertIn(('wpctl', 'set-volume', '120', '0.45'), self.ran)
        self.assertIn(('systemctl', '--user', 'restart', 'rose-jbl-keepalive'), self.ran)

    def test_nothing_else_stays_on_the_adapter_of_the_jbl(self):
        self.bluez.others.append('/org/bluez/hci1/dev_KEYBOARD')
        self.link.step()
        self.link.step()
        self.assertEqual(self.bluez.removed, [('hci1', '/org/bluez/hci1/dev_KEYBOARD')])
        self.assertEqual((self.bluez.calls, self.ran), ([], []))            # the JBL plays on

    def test_strangers_are_the_bound_ones_only(self):
        def device(address, **bound):
            return {'org.bluez.Device1': {'Address': address, **bound}}
        known = {'/org/bluez/hci1': {}, '/org/bluez/hci1/dev_J': device(JBL, Paired=True, Connected=True),
                 '/org/bluez/hci1/dev_K': device('AA:00:00:00:00:01', Paired=True, Connected=False),
                 '/org/bluez/hci1/dev_S': device('AA:00:00:00:00:02', Paired=False, Connected=False),
                 '/org/bluez/hci0/dev_K': device('AA:00:00:00:00:01', Paired=True)}
        real = jbl_link.Bluez.__new__(jbl_link.Bluez)
        manager = type('Manager', (), {'GetManagedObjects': lambda self, timeout: known})()
        real.bus = type('Bus', (), {'get_object': lambda self, *a: None})()
        real.dbus = type('DBus', (), {'Interface': staticmethod(lambda *a: manager), 'DBusException': RuntimeError})
        self.assertEqual(real.strangers('hci1', JBL), ['/org/bluez/hci1/dev_K'])

    def test_connected_without_sound_counts_as_away(self):
        self.there = None
        self.assertEqual(self.link.step(), 'the JBL is away')

    def test_adapters_are_told_apart_by_their_wires(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, wire in (('hci0', 'platform/serial0/serial0-0'), ('hci1', 'platform/usb1/1-1/1-1:1.0')):
                (root / 'devices' / wire).mkdir(parents=True)
                (root / 'bluetooth' / name).mkdir(parents=True)
                (root / 'bluetooth' / name / 'device').symlink_to(root / 'devices' / wire)
            (root / 'bluetooth/hci0:12').mkdir()
            self.assertEqual(jbl_link.adapters(root), ('hci0', ['hci1']))
            switch = root / 'rfkill/rfkill7'
            switch.mkdir(parents=True)
            for key, value in (('name', 'hci1'), ('soft', '1'), ('index', '7')):
                (switch / key).write_text(value + '\n')
            device = root / 'device'
            device.touch()
            self.assertFalse(jbl_link.unblock('hci0', root, device))
            self.assertTrue(jbl_link.unblock('hci1', root, device))
            self.assertEqual(device.read_bytes(), struct.pack('IBBBB', 7, 2, 2, 0, 0))


if __name__ == '__main__':
    unittest.main()
