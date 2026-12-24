#!/usr/bin/env python3
"""Nexus power policy for Syra. Shutdown requests leave mains connected."""
import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
BOOT_ID = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
OPT_OUT = 'syra-wake-off'
KINDS = ('goodnight', 'sleep', 'maintenance', 'safety')


class NotConfigured(RuntimeError):
    """The protected relay needs a local configuration."""


def tell_tom(reason):
    # The boot unit may run before the desktop. Keep the report in the journal too.
    print('Tom, check Syra. ' + reason, file=sys.stderr, flush=True)
    try:
        subprocess.run(['notify-send', '-u', 'critical', '-t', '0', 'Tom, check Syra', reason],
                       env=dict(os.environ, DBUS_SESSION_BUS_ADDRESS=f'unix:path=/run/user/{os.getuid()}/bus'),
                       capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


class Power:
    def __init__(self, directory=None, clock=None, command=None, relay=None, sleep=None):
        self.directory = directory or ROOT / 'private'
        self.config = self.directory / 'smartplug.json'
        self.clock = clock or time.time
        self.command = command or self.run_command
        self.sleep = sleep or time.sleep
        self.relay = relay or self.tuya
        self.state_file = self.directory / 'syra-power.json'

    @staticmethod
    def run_command(command):
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise RuntimeError('Command failed: ' + command[0] + ' (exit ' + str(result.returncode) + ')')
        return result

    @contextmanager
    def locked(self):
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(self.directory / 'syra-power.lock', os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(descriptor, 'w') as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            yield

    def read(self):
        return json.loads(self.state_file.read_text()) if self.state_file.exists() else {'status': 'idle'}

    def write(self, state):
        with tempfile.NamedTemporaryFile(mode='w', dir=self.directory, delete=False) as file:
            json.dump(state, file)
            file.flush()
            os.fsync(file.fileno())
            temporary = Path(file.name)
        temporary.replace(self.state_file)
        descriptor = os.open(self.directory, os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def plug_config(self):
        try:
            value = json.loads(self.config.read_text())
        except (OSError, ValueError):
            raise NotConfigured('The plug configuration is missing or unreadable; no relay command was sent') from None
        if not isinstance(value, dict) or value.get('backend') != 'tuya' or value.get('powers_syra') is not True:
            raise NotConfigured('Select the protected Tuya plug that powers Syra')
        if not value.get('local_key') or not value.get('device_id'):
            raise NotConfigured('Tuya local key is missing. No relay command was sent.')
        return value

    @staticmethod
    def tuya(config, action):
        from smartplug import tuya_control
        return tuya_control(config, action)

    def record(self, status, **fields):
        state = dict(status=status, boot_id=BOOT_ID, at=self.clock(), **fields)
        self.write(state)
        return state

    def asleep(self, by, why):
        if not by.strip() or not why.strip():
            raise ValueError('Name and reason are required')
        with self.locked():
            return self.record('asleep', by=by, why=why)

    def cancel(self):
        with self.locked():
            state = self.read()
            if state.get('status') == 'asleep':
                return state
            return self.record('cancelled', reason='Explicit cancellation. Check Syra locally.')

    def on(self):
        """Only a successful deliberate ON can release a persistent sleep request."""
        with self.locked():
            state = self.read()
            if state.get('status') != 'asleep':
                self.record('manual_on_requested')
            config = self.plug_config()
            on = self.relay(config, 'status')['on']
            if on is False:
                if self.relay(config, 'on')['on'] is not True:
                    raise RuntimeError('ON unconfirmed. Inspect Syra before trying again.')
            elif on is not True:
                raise RuntimeError('Relay state unknown')
            self.record('manual_on')
            (self.directory / OPT_OUT).unlink(missing_ok=True)
            return {'status': 'manual_on', 'on': True,
                    'note': 'Power confirmed. A halted Pi with power may need its local button.'}

    @staticmethod
    def eligible(state):
        # The retired ping-based worker cannot produce a verified goodnight.
        # No producer until Tom approves a cut and halt evidence is reviewed.
        return (state.get('status') == 'completed' and state.get('kind') == 'goodnight'
                and state.get('halt_verified') is True and state.get('off_verified') is True
                and isinstance(state.get('by'), str) and bool(state['by'].strip())
                and re.fullmatch(r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}', str(state.get('boot_id')))
                and state['boot_id'] != BOOT_ID)

    def wake(self, attempts=20, pause=15):
        """Recheck consent between read retries. Spend a goodnight before one ON."""
        for number in range(1, attempts + 1):
            with self.locked():
                if (self.directory / OPT_OUT).exists():
                    return {'status': 'skipped', 'reason': OPT_OUT}
                state = self.read()
                if state.get('status') == 'asleep':
                    return {'status': 'skipped', 'reason': 'Persistent sleep request'}
                if not self.eligible(state):
                    return {'status': 'skipped', 'reason': 'No verified goodnight from an earlier boot. Check Syra locally.'}
                config = self.plug_config()
                if state.get('device_id') != config['device_id']:
                    raise RuntimeError('Goodnight belongs to another or unknown plug')
                try:
                    on = self.relay(config, 'status')['on']
                    if type(on) is not bool:
                        raise RuntimeError('Unknown relay state')
                except (RuntimeError, OSError, KeyError, TypeError, ValueError):
                    if number == attempts:
                        self.record('failed', reason='Relay status unavailable')
                        raise RuntimeError('Relay status unavailable. Inspect Syra locally.') from None
                else:
                    if (self.directory / OPT_OUT).exists():
                        return {'status': 'skipped', 'reason': OPT_OUT}
                    self.record('wake_consumed')
                    if on:
                        return {'status': 'already_on', 'attempts': number,
                                'reason': 'Plug already on. Check whether Syra needs her button.'}
                    if self.relay(config, 'on')['on'] is not True:
                        raise RuntimeError('ON unconfirmed. Inspect Syra before trying again.')
                    return self.record('switched_on', attempts=number)
            self.sleep(pause)

    def shutdown(self, kind, by):
        """An explicit OS request gives no evidence that the halt finished."""
        if kind not in KINDS or not by.strip():
            raise ValueError('Shutdown requires a kind and a requester')
        with self.locked():
            current = self.read()
            # A hold governs wake only. Keep the original requester and reason
            # even if an emergency stop interrupts a scheduled sleep.
            state = dict(status='pending', kind=kind, by=by, relay='unknown',
                         boot_id=BOOT_ID, at=self.clock())
            if current.get('status') == 'asleep':
                current['last_shutdown'] = state
            else:
                current = state
            self.write(current)
            try:
                self.command(['ssh', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                              '-o', 'ConnectTimeout=5', 'rose', 'sudo -n /usr/bin/systemctl poweroff'])
            except Exception:
                state.update(status='failed', reason='Shutdown unconfirmed. Check Syra locally.')
                self.write(current)
                raise
            state.update(status='unverified', reason='SSH accepted shutdown. Halt unverified. Leave power connected.')
            self.write(current)
            return state

    def cut(self, token):
        """Absorb old transient units still pointing at this script."""
        with self.locked():
            state = self.read()
            if state.get('status') != 'pending' or not token or state.get('generation') != token:
                return {'status': 'ignored'}
            return self.record('blocked', reason='Old timer refused. Check Syra locally. Leave power connected.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['on', 'wake', 'asleep', 'shutdown', 'cancel', 'status', '_cut'])
    parser.add_argument('generation', nargs='?', help=argparse.SUPPRESS)
    parser.add_argument('--kind', choices=KINDS)
    parser.add_argument('--by')
    parser.add_argument('--why')
    parser.add_argument('--dry-run', action='store_true', help='Describe the request without taking action')
    args = parser.parse_args()
    if args.generation is not None and args.action != '_cut':
        parser.error('Unexpected extra argument')
    if args.action == 'asleep' and not (args.by and args.by.strip() and args.why and args.why.strip()):
        parser.error('asleep requires --by NAME and --why REASON')
    if args.action == 'shutdown' and not (args.kind and args.by and args.by.strip()):
        parser.error('shutdown requires --kind and --by NAME')
    if args.dry_run:
        print(json.dumps({'action': args.action, 'executed': False,
                          'policy': 'Wake once after verified goodnight only. Shutdown leaves mains connected.'}))
        return
    if os.uname().nodename.lower() != 'nexus':
        raise RuntimeError('Run this controller on Nexus')
    power = Power()
    if args.action == '_cut':
        result = power.cut(args.generation)
    elif args.action == 'status':
        with power.locked():
            result = power.read()
    elif args.action == 'asleep':
        result = power.asleep(args.by, args.why)
    elif args.action == 'shutdown':
        result = power.shutdown(args.kind, args.by)
    else:
        result = getattr(power, args.action)()
    print(json.dumps(result, indent=2))
    if result.get('reason') and result['status'] in ('blocked', 'unverified', 'already_on', 'failed'):
        tell_tom(result['reason'])


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        tell_tom(str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__ + '. Inspect Syra locally.')
        sys.exit(1)
