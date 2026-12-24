#!/usr/bin/env python3
"""Nexus-side graceful Syra shutdown with a cancellable five-minute Tuya cut."""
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
import uuid

ROOT = Path(__file__).resolve().parent
DELAY = 300
BOOT_ID = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
OPT_OUT = 'syra-wake-off'                                   # touch private/syra-wake-off: Nexus leaves the plug alone at boot
KNOWN_ADDRESSES = ('192.168.100.108', '192.168.100.7')      # her fixed address, and the one she had by DHCP


class NotConfigured(RuntimeError):
    """Asking again will not help: somebody has to fill in the configuration."""


def syra_addresses():
    """Every address Syra may have, the one `ssh rose` uses first. A wrong extra one can only prevent a cut, never cause one."""
    found = []
    try:
        lines = subprocess.run(['ssh', '-G', 'rose'], capture_output=True, text=True, timeout=5).stdout.splitlines()
        found = [line.split(None, 1)[1] for line in lines if line.startswith('hostname ')]
    except (OSError, subprocess.SubprocessError):
        pass
    return list(dict.fromkeys(found + list(KNOWN_ADDRESSES)))


def syra_answers():
    return any(subprocess.run(['ping', '-c', '1', '-W', '2', address],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4).returncode == 0
        for address in syra_addresses())


class Power:
    def __init__(self, directory=None, config=None, clock=None, command=None, relay=None, sleep=None):
        self.directory = directory or ROOT / 'private'
        self.config = config or self.directory / 'smartplug.json'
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
            temporary = Path(file.name)
        temporary.replace(self.state_file)

    def plug_config(self):
        try:
            value = json.loads(self.config.read_text())
        except (OSError, ValueError):
            raise NotConfigured('The plug configuration is missing or unreadable; no relay command was sent') from None
        if value.get('backend') != 'tuya' or value.get('powers_syra') is not True:
            raise NotConfigured('Select the protected Tuya plug that powers Syra')
        if not value.get('local_key') or not value.get('device_id'):
            raise NotConfigured('Tuya local key is missing; no SSH shutdown or relay command was sent')
        return value

    @staticmethod
    def tuya(config, action):
        from smartplug import tuya_control
        return tuya_control(config, action)

    def cancel_locked(self, reason):
        state = self.read()
        unit = state.get('unit', '')
        if state.get('status') == 'pending':
            # Invalidate the generation BEFORE stopping a timer or touching the relay.
            state.update(status='cancelled', cancelled_at=self.clock(), reason=reason)
            self.write(state)
            if re.fullmatch(r'noobia-syra-powercut-[0-9a-f]{32}', unit):
                try:
                    self.command(['systemctl', '--user', 'stop', unit + '.timer', unit + '.service'])
                except (RuntimeError, OSError, subprocess.SubprocessError):
                    pass  # Generation checks still prevent stale workers from cutting power.
        return state

    def cancel(self):
        with self.locked():
            return self.cancel_locked('explicit cancellation')

    def on(self):
        with self.locked():
            state = self.cancel_locked('turn-on request')
            result = self.relay(self.plug_config(), 'on')
            return dict(result, pending_shutdown_revoked=state.get('status') == 'cancelled')

    def wake(self, attempts=20, pause=15):
        """Make sure Syra has power. Only ever switches ON; never cycles the relay.

        Meant for Nexus's boot, when the Wi-Fi may need a while: tries again until the plug answers. A cut left
        over from before is revoked. A shutdown asked for while this is still trying wins, and ends it.
        """
        revoked = False
        problem = ''
        for number in range(1, attempts + 1):
            with self.locked():
                if (self.directory / OPT_OUT).exists():
                    return {'status': 'skipped', 'reason': 'switched off by private/' + OPT_OUT}
                state = self.read()
                # The unit may have waited for Wi-Fi. Wall time can jump at boot.
                # Older pending timers without a boot ID need explicit cancellation.
                if state.get('status') in ('pending', 'completed', 'failed') and state.get('boot_id', BOOT_ID) == BOOT_ID:
                    return {'status': 'skipped', 'reason': 'shutdown from this boot or unknown boot; it stands'}
                config = self.plug_config()     # NotConfigured ends it here: nothing is revoked or sent
                try:
                    on = self.relay(config, 'status')['on']
                    if state.get('status') == 'pending':
                        self.cancel_locked('wake request')
                        revoked = True
                    if on:
                        return {'status': 'already_on', 'attempts': number, 'pending_shutdown_revoked': revoked,
                                'note': 'Nothing was switched. If Syra is halted although the plug is on, she needs her '
                                        'power button: a halted Pi starts only when its power returns.'}
                    self.relay(config, 'on')
                    return {'status': 'switched_on', 'attempts': number, 'pending_shutdown_revoked': revoked}
                except Exception as exc:        # the plug or the network is not there yet
                    problem = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
            if number < attempts:
                self.sleep(pause)               # outside the lock, so that others can act meanwhile
        raise RuntimeError(f'The plug did not answer in {attempts} attempts ({problem})')

    def shutdown(self):
        with self.locked():
            self.cancel_locked('replacement shutdown request')
            config = self.plug_config()
            # Verify credentials with a read before halting the computer.
            self.relay(config, 'status')
            self.command(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5',
                          'rose', 'sudo -n /usr/bin/systemctl poweroff'])
            token = uuid.uuid4().hex
            unit = 'noobia-syra-powercut-' + token
            now = self.clock()
            state = dict(status='pending', generation=token, unit=unit,
                         requested_at=now, cut_at=now + DELAY, boot_id=BOOT_ID)
            self.write(state)
            try:
                self.command(['systemd-run', '--user', '--collect', '--unit=' + unit,
                    '--on-active=300s', '--timer-property=AccuracySec=1s',
                    str(ROOT / '.venv/bin/python'), str(ROOT / 'syra_power.py'), '_cut', token])
            except Exception:
                state.update(status='failed', reason='Timer could not be scheduled; power remains on')
                self.write(state)
                raise
            return state

    def cut(self, token):
        with self.locked():
            state = self.read()
            if state.get('status') != 'pending' or state.get('generation') != token:
                return {'status': 'ignored', 'reason': 'revoked or stale generation'}
            if self.clock() < state['cut_at']:
                return {'status': 'ignored', 'reason': 'five-minute delay has not elapsed'}
            # A machine that has come back online must not be cut by an old plan.
            reachable = syra_answers()
            if reachable:
                state.update(status='cancelled', reason='Syra is online again; automatic cut refused')
                self.write(state)
                return state
            try:
                self.relay(self.plug_config(), 'off')
                state.update(status='completed', completed_at=self.clock())
            except Exception:
                state.update(status='failed', reason='Tuya cut failed; inspect plug configuration')
                self.write(state)
                raise
            self.write(state)
            return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['on', 'wake', 'shutdown', 'cancel', 'status', '_cut'],
                        help='on cancels pending cuts first; wake does the same patiently and only when needed (for Nexus boot); shutdown sends SSH poweroff then schedules a cut in 300 seconds')
    parser.add_argument('generation', nargs='?', help=argparse.SUPPRESS)
    parser.add_argument('--config', type=Path, default=ROOT / 'private/smartplug.json')
    parser.add_argument('--dry-run', action='store_true', help='Describe the action without SSH, timers, relay commands, or state changes')
    args = parser.parse_args()
    if args.dry_run:
        print(json.dumps({'action': args.action, 'delay_seconds': DELAY, 'executed': False,
                          'order': 'wake: stop if opted out, read the relay, turn it on only if it is off, try again while it does not answer; shutdown: verify relay credentials, SSH poweroff, wait 300 seconds, cut only if still valid; on: revoke pending generation, cancel timer, turn relay on'}))
        return
    if os.uname().nodename.lower() != 'nexus':
        raise RuntimeError('Run this controller on Nexus; its delayed worker must survive Syra shutdown')
    power = Power(config=args.config)
    if args.action == '_cut':
        if not args.generation:
            parser.error('Internal worker requires a generation')
        result = power.cut(args.generation)
    elif args.action == 'status':
        with power.locked():
            result = power.read()
    else:
        result = getattr(power, args.action)()
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('Syra power operation failed: ' + (str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__), file=sys.stderr)
        sys.exit(1)
