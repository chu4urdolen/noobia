#!/usr/bin/env python3
"""Rose's body senses on Syra (backlog R04), built on common/autonomy/sensekit.

Each sense reads Syra read-only, compares with its saved state and emits a
``NOOBIA Pn <sense> <event> ...`` line only on a change, never per sample.
The shared autonomyd reads those lines from journald; patterns in
``patterns.json`` decide which ones reach Rose.

    rose-senses --once --dry-run     # print what would be emitted, save nothing
    rose-senses --once               # one pass, emit, save state
    rose-senses                      # loop (intervals below) until SIGTERM

Priorities: every event meant for Rose is P1, so its chunk closes at once
and goes through the patterns (Rose's autonomyd runs without "combine":
only matched lines reach her, Tom 2026-11-29). thermal.warm and disk.ok are
P3 and have no pattern. The senses fire on changes only, so P1 stays rare.

Senses: body (temperature band, throttling, free disk), usb (Rose's known
devices attached/detached), net (Wi-Fi link, Nexus reachability), service
(Rose's user services active/failed). The camera is deliberately not polled:
it would compete with the rose_camera tool for the device.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
for extra in (NOOBIA, NOOBIA / 'common/autonomy'):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))
os.environ.setdefault('NOOBIA_SENSES_STATE_DIR',
                      str(Path.home() / '.local/state/rose-senses'))

from common.autonomy.sensekit.kit import Event, Sense, band  # noqa: E402
from common.autonomy.sensekit.loop import SenseScheduler  # noqa: E402
import quiet_time  # noqa: E402
import sense_choice  # noqa: E402

# Rose's known USB devices: vendor:product -> name (R01 inventory, 2026-11-29).
KNOWN_USB = {'2886:001a': 'microphone', '0bda:d723': 'lolth_wifi', '3151:3020': 'receiver',
             '1d50:6002': 'ubertooth', '1546:01a8': 'gnss_receiver', '2357:0141': 'wifi_antenna'}   # last three: Tom, 2026-12-24
USER_SERVICES = ('rose-chat', 'rose-chat-gui', 'rose-display-media', 'rose-hardware-watch',
                 'rose-jbl-keepalive', 'noobia-speech')
NEXUS = (os.environ.get('ROSE_NEXUS_HOST', '192.168.100.106'), 8080)   # inference proxy


def run(argv, timeout=5):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ''


class Body(Sense):
    name = 'body'
    # Pi 5 soft-throttles at 80 C and hard at 85 C.
    LEVELS = [('normal', 65.0), ('warm', 75.0), ('hot', None)]

    def __init__(self, zone=Path('/sys/class/thermal/thermal_zone0/temp'), home=Path.home()):
        self.zone, self.home = zone, home

    def observe(self):
        temp = int(self.zone.read_text().strip()) / 1000.0
        throttled = run(['vcgencmd', 'get_throttled']).strip().partition('=')[2] or 'unknown'
        disk = os.statvfs(self.home)
        free_pct = 100.0 * disk.f_bavail / disk.f_blocks if disk.f_blocks else 0.0
        return {'temp_c': round(temp, 1), 'throttled': throttled, 'free_pct': round(free_pct, 1)}

    def detect(self, prev, obs, now):
        events = []
        level = band(obs['temp_c'], self.LEVELS, prev.get('level'), hysteresis=2.0)
        if prev and level != prev.get('level'):
            events.append(Event(f'thermal.{level}', {'temp_c': obs['temp_c']},
                                f'Syra is {level} at {obs["temp_c"]} C', priority=3 if level == 'warm' else 1))
        # Bits 0-3 are "now": undervoltage, frequency capped, throttled, soft limit.
        now_bits = obs['throttled'] not in ('unknown', '0x0') and int(obs['throttled'], 16) & 0xF
        if prev and bool(now_bits) != bool(prev.get('throttling')):
            events.append(Event('throttle.on' if now_bits else 'throttle.off', {'flags': obs['throttled']},
                                'Syra is throttling' if now_bits else 'Syra stopped throttling',
                                priority=1))
        low = obs['free_pct'] < 10.0
        if prev and low != bool(prev.get('disk_low')):
            events.append(Event('disk.low' if low else 'disk.ok', {'free_pct': obs['free_pct']},
                                f'{obs["free_pct"]} percent of the disk is free', priority=1 if low else 3))
        return events, {'level': level, 'throttling': bool(now_bits), 'disk_low': low, **obs}


class Usb(Sense):
    name = 'usb'

    def __init__(self, root=Path('/sys/bus/usb/devices')):
        self.root = root

    def observe(self):
        present = set()
        for dev in self.root.glob('*'):
            try:
                ident = (dev / 'idVendor').read_text().strip() + ':' + (dev / 'idProduct').read_text().strip()
            except OSError:
                continue
            if ident in KNOWN_USB:
                present.add(KNOWN_USB[ident])
        return {'present': sorted(present), 'known': sorted(KNOWN_USB.values())}

    def detect(self, prev, obs, now):
        events = []
        if 'present' in prev:
            before, after = set(prev['present']), set(obs['present'])
            if 'known' in obs:       # a device we only now learned to recognise was not plugged in just now
                before |= after - set(prev.get('known', ('microphone', 'lolth_wifi', 'receiver')))
            for name in sorted(after - before):
                events.append(Event('device.attached', {'device': name}, f'{name} was plugged in',
                                    priority=1, key=f'attached.{name}'))
            for name in sorted(before - after):
                events.append(Event('device.detached', {'device': name}, f'{name} was unplugged',
                                    priority=1, key=f'detached.{name}'))
        return events, obs


class Net(Sense):
    name = 'net'

    def __init__(self, operstate=Path('/sys/class/net/wlan0/operstate'), nexus=NEXUS):
        self.operstate, self.nexus = operstate, nexus

    def observe(self):
        try:
            link = self.operstate.read_text().strip()
        except OSError:
            link = 'missing'
        try:
            with socket.create_connection(self.nexus, timeout=3):
                nexus = True
        except OSError:
            nexus = False
        return {'link': link, 'nexus': nexus}

    def detect(self, prev, obs, now):
        events = []
        if prev:
            if obs['link'] != prev.get('link'):
                up = obs['link'] == 'up'
                events.append(Event('wifi.up' if up else 'wifi.down', {'state': obs['link']},
                                    'Wi-Fi is back' if up else 'Wi-Fi link is down', priority=1))
            if obs['nexus'] != prev.get('nexus'):
                events.append(Event('nexus.reachable' if obs['nexus'] else 'nexus.unreachable', {},
                                    'Nexus answers again' if obs['nexus'] else 'Nexus does not answer',
                                    priority=1, cooldown_s=300, key='nexus'))
        return events, obs


class Services(Sense):
    name = 'service'

    def __init__(self, units=USER_SERVICES):
        self.units = units

    def observe(self):
        out = run(['systemctl', '--user', 'is-active'] + [u + '.service' for u in self.units])
        states = out.split()
        if len(states) != len(self.units):
            raise RuntimeError('systemctl --user gave no answer')
        return {'states': dict(zip(self.units, states))}

    def detect(self, prev, obs, now):
        events = []
        before = prev.get('states')
        if before:
            for unit, state in obs['states'].items():
                old = before.get(unit)
                if old is None or state == old:
                    continue
                if state == 'active':
                    events.append(Event('unit.active', {'unit': unit}, f'{unit} is running again', priority=1))
                elif state in ('failed', 'inactive'):
                    events.append(Event(f'unit.{state}', {'unit': unit}, f'{unit} is {state}', priority=1))
        return events, obs


class Clock(Sense):
    """A new local day (Europe/Sofia on Syra): time to write Yesterday (R07).
    After days switched off it fires once, on the first pass of the new day."""
    name = 'clock'

    def __init__(self, now=time.time):
        self.now = now

    def observe(self):
        return {'day': time.strftime('%Y-%m-%d', time.localtime(self.now()))}

    def detect(self, prev, obs, now):
        events = []
        if prev.get('day') and obs['day'] != prev['day']:
            events.append(Event('day.new', {'date': obs['day']}, f'A new day began: {obs["day"]}', priority=1))
        return events, obs


class Quiet(Sense):
    """The time offered to Rose after a silence as long as she chose (quiet_time.py). Off without her choice, and while she is paused."""
    name = 'quiet'

    def __init__(self, choice=quiet_time.CHOICE, paused=quiet_time.paused, last=quiet_time.last_moment, now=time.time):
        self.choice, self.paused, self.last, self.now = choice, paused, last, now

    def observe(self):
        choice = None if self.paused() else quiet_time.read_choice(self.choice)
        if not choice:
            return {'due': False}
        clock = time.strftime('%H:%M', time.localtime(self.now()))
        minutes = int((self.now() - (self.last() or 0)) // 60)
        return {'due': minutes >= choice['minutes'] and quiet_time.within(clock, choice['from'], choice['to']),
                'minutes': minutes, 'every': choice['minutes']}

    def detect(self, prev, obs, now):
        # The offer itself reaches her inbox and so ends the silence; the second condition holds if it could not be delivered.
        if not obs['due'] or now - prev.get('offered', 0) < obs['every'] * 60:
            return [], prev
        return [Event('time', {'minutes': obs['minutes']}, 'Nothing has asked for you for a while', priority=1)], {'offered': now}


SENSES = {'body': (Body, 60), 'usb': (Usb, 10), 'net': (Net, 30), 'service': (Services, 30),
          'clock': (Clock, 60), 'quiet': (Quiet, 60)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--once', action='store_true', help='one pass of every sense, then exit')
    parser.add_argument('--dry-run', action='store_true', help='print lines, emit and save nothing')
    parser.add_argument('--only', choices=sorted(SENSES), action='append', help='run only this sense')
    args = parser.parse_args(argv)
    import sense as sense_mod  # common/autonomy/sense.py: journald, ident noobia-sense
    chosen = {k: v for k, v in SENSES.items() if not args.only or k in args.only}
    gate = sense_choice.Gate()
    if args.once:
        results = {}
        for name, (cls, _) in chosen.items():
            if args.dry_run:                    # reads and saves nothing of a closed sense either
                results[name] = cls().run(dry_run=True)[0] if gate.open(name) else {'ok': True, 'closed': True}
            else:
                one = cls()
                results[name] = gate.watched(name, lambda s=one: s.run(sense_mod=sense_mod)[0], sense_choice.forgetting(one))()
        print(json.dumps(results))
        return 0 if all(r.get('ok') for r in results.values()) else 1
    scheduler = SenseScheduler()
    for name, (cls, interval) in chosen.items():
        sense_obj = cls()
        scheduler.register(name, gate.watched(name, lambda s=sense_obj: s.run(sense_mod=sense_mod)[0], sense_choice.forgetting(sense_obj)), interval)
    scheduler.run_forever()
    return 0


if __name__ == '__main__':
    sys.exit(main())
