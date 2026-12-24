#!/usr/bin/env python3
"""Keeps Syra's built-in Bluetooth adapter for the JBL alone (Tom, 24 December 2026). User service rose-jbl-link.

- The built-in adapter (on the board's serial line) takes no new devices, and whatever is paired with it anyway is taken off it at once: a
  sleeping Bluetooth Low Energy keyboard there broke up Rose's voice, most likely because Linux keeps searching for it over the same radio. When the JBL is away it is called back over the audio channel
  (A2DP) only: a plain Connect() chose Bluetooth Low Energy, which carries no sound.
- After every return its volume is what it was before, and the keep-alive starts afresh.
- The USB adapter is switched on for everything else: keyboard, browser, pairing.
Nothing here pairs or searches, and the JBL's own pairing is never removed. A search that another program starts on the built-in adapter can only
be reported: BlueZ lets nobody else end it. A JBL that is switched off is asked again every 10 to 60 seconds."""
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import time

JBL = os.environ.get('ROSE_JBL_ADDRESS', '54:15:89:73:C2:95')
A2DP_SINK = '0000110b-0000-1000-8000-00805f9b34fb'
SYS = Path('/sys/class')


def adapters(root=SYS):
    """(built-in, others) as names like hci1, told apart by how they are wired and not by their number, which changes."""
    names = sorted(p.name for p in (root / 'bluetooth').glob('hci*') if ':' not in p.name)
    usb = {n for n in names if '/usb' in os.path.realpath(root / 'bluetooth' / n / 'device')}
    return next((n for n in names if n not in usb), None), sorted(usb)


def unblock(name, root=SYS, device='/dev/rfkill'):
    """Lift the software block of one adapter."""
    for switch in (root / 'rfkill').glob('rfkill*'):
        if (switch / 'name').read_text().strip() == name and (switch / 'soft').read_text().strip() == '1':
            with open(device, 'wb', buffering=0) as file:
                file.write(struct.pack('IBBBB', int((switch / 'index').read_text()), 2, 2, 0, 0))     # bluetooth, change this one, unblocked
            return True
    return False


def run(*command):
    return subprocess.run(command, capture_output=True, text=True, timeout=15).stdout


def sink():
    """(id, volume) of the JBL in PipeWire, or None."""
    found = re.search(r'(\d+)\. JBL[^\[\n]*\[vol: ([\d.]+)', run('wpctl', 'status'))
    return (found[1], float(found[2])) if found else None


class Link:
    def __init__(self, bluez, sink=sink, run=run, clock=time.monotonic, adapters=adapters, unblock=unblock):
        self.bluez, self.sink, self.run, self.clock, self.adapters, self.unblock = bluez, sink, run, clock, adapters, unblock
        self.volume, self.away, self.wait, self.again, self.searching = None, False, 10, 0, False

    def step(self):
        home, others = self.adapters()
        for name in others:
            if self.bluez.get(name, None, 'Powered') is False:
                self.unblock(name)
                self.bluez.set(name, 'Powered', True)
        if home is None:
            return 'no built-in adapter'
        if self.bluez.get(home, None, 'Powered') is False:
            self.unblock(home)
            self.bluez.set(home, 'Powered', True)
        for key in ('Pairable', 'Discoverable'):
            if self.bluez.get(home, None, key):
                self.bluez.set(home, key, False)
        for path in self.bluez.strangers(home, JBL):
            problem = self.bluez.remove(home, path)
            print(f'took another device off the adapter of the JBL: {problem or "done"}', flush=True)
        searching = bool(self.bluez.get(home, None, 'Discovering'))
        if searching and not self.searching:
            print('another program is searching over the adapter of the JBL; her voice may break up', flush=True)
        self.searching = searching
        there = self.sink() if self.bluez.get(home, JBL, 'Connected') else None
        if there:
            if self.away:
                self.away, self.wait = False, 10
                self.run('wpctl', 'set-default', there[0])
                if self.volume is not None:
                    self.run('wpctl', 'set-volume', there[0], str(self.volume))
                self.run('systemctl', '--user', 'restart', 'rose-jbl-keepalive')
                return 'the JBL is back'
            self.volume = there[1]
            return ''
        first, self.away = not self.away, True
        if first:
            self.again = self.clock() + 5           # a moment for the JBL to come back by itself
            return 'the JBL is away'
        if self.clock() < self.again:
            return ''
        problem = self.bluez.call(home, JBL, A2DP_SINK)
        self.wait = min(60, self.wait * 2) if problem else 10
        self.again = self.clock() + self.wait
        return f'called the JBL: {problem or "answered"}'


class Bluez:
    def __init__(self):
        import dbus
        self.dbus, self.bus = dbus, dbus.SystemBus()

    def object(self, adapter, address=None):
        return self.bus.get_object('org.bluez', f'/org/bluez/{adapter}' + (f'/dev_{address.replace(":", "_")}' if address else ''))

    def get(self, adapter, address, key):
        try:
            return bool(self.object(adapter, address).Get('org.bluez.Device1' if address else 'org.bluez.Adapter1', key,
                                                          dbus_interface='org.freedesktop.DBus.Properties', timeout=5))
        except self.dbus.DBusException:
            return None

    def set(self, adapter, key, value):
        try:
            self.object(adapter).Set('org.bluez.Adapter1', key, self.dbus.Boolean(value), dbus_interface='org.freedesktop.DBus.Properties', timeout=10)
        except self.dbus.DBusException as exc:
            print(f'{adapter} {key}: {exc.get_dbus_message()}', flush=True)

    def strangers(self, adapter, address):
        """Devices other than `address` that the adapter is bound to. Ones merely seen in a search do no harm and stay."""
        manager = self.dbus.Interface(self.bus.get_object('org.bluez', '/'), 'org.freedesktop.DBus.ObjectManager')
        try:
            known = manager.GetManagedObjects(timeout=5)
        except self.dbus.DBusException:
            return []
        return [str(path) for path, faces in known.items() if (device := faces.get('org.bluez.Device1')) and str(path).startswith(f'/org/bluez/{adapter}/')
                and str(device['Address']).upper() != address.upper() and any(device.get(k) for k in ('Paired', 'Bonded', 'Trusted', 'Connected'))]

    def remove(self, adapter, path):
        try:
            self.object(adapter).RemoveDevice(self.dbus.ObjectPath(path), dbus_interface='org.bluez.Adapter1', timeout=10)
        except self.dbus.DBusException as exc:
            return exc.get_dbus_message() or exc.get_dbus_name()

    def call(self, adapter, address, profile):
        try:
            self.object(adapter, address).ConnectProfile(profile, dbus_interface='org.bluez.Device1', timeout=20)
        except self.dbus.DBusException as exc:
            return exc.get_dbus_message() or exc.get_dbus_name()


def main():
    link, last = Link(Bluez()), None
    while True:
        try:
            said = link.step()
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            said = f'{type(exc).__name__}: {exc}'
        if said and said != last:
            print(said, flush=True)
        last = said or last
        time.sleep(3)


if __name__ == '__main__':
    sys.exit(main())
