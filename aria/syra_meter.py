"""Read Syra's Tuya meter on Nexus. Never request shutdown or change the relay."""
import argparse
import json
import math
import os
import sys
import time

from syra_power import BOOT_ID, Power

INTERVAL = 2
ARM_SECONDS = 300
TRACE_SECONDS = 180


def sample(config):
    """Keep the raw refresh separate from the plug's possibly cached snapshot."""
    import tinytuya

    device = tinytuya.OutletDevice(config['device_id'], config['host'], config['local_key'])
    try:
        device.set_version(float(config.get('version', '3.3')))
        device.set_socketTimeout(1)
        device.set_socketRetryLimit(1)
        device.set_socketPersistent(True)
        reply = device.updatedps([21, 22, 23])
        status = device.status()
        switch = str(config.get('switch_dps', '1'))
        on = status['dps'][switch]
        if type(on) is not bool or 'Err' in status:
            raise ValueError('unknown relay')
        refreshed = reply.get('dps', {}) if isinstance(reply, dict) and 'Err' not in reply else {}
        row = dict(on=on, refreshed=[])
        for key in ('21', '22', '23'):
            if key in refreshed:
                row['refreshed'].append(key)
            value = refreshed.get(key, status['dps'].get(key))
            if type(value) is not int or value < 0:
                raise ValueError('invalid meter')
            row['dp' + key] = value
        return row
    except Exception:
        # Never pass library diagnostics or device payloads into a trace.
        return {'error': 'reading unavailable'}
    finally:
        device.close()


def goodnight(state):
    if state.get('status') == 'asleep':
        state = state.get('last_shutdown', {})
    if (state.get('boot_id') == BOOT_ID and state.get('kind') == 'goodnight'
            and state.get('status') == 'unverified' and isinstance(state.get('by'), str)
            and state['by'].strip() and type(state.get('at')) in (int, float)
            and math.isfinite(state['at'])):
        return state['at']
    return None


def watch(power, config, emit, previous):
    """Observe the controller's atomic records without taking its shutdown lock."""
    start = time.monotonic()
    deadline = start + ARM_SECONDS
    tick = start
    accepted = None
    while time.monotonic() < deadline:
        now = time.monotonic()
        stamp = goodnight(power.read())
        if accepted is None and stamp is not None and stamp != previous:
            accepted = stamp
            deadline = now + TRACE_SECONDS
            emit(dict(event='ssh_accept_seen', elapsed_s=round(now - start, 3), requested_at=stamp))
        elif accepted is not None and stamp != accepted:
            emit(dict(event='request_changed'))
            return False
        if now >= tick:
            reading = sample(config)
            end = time.monotonic()
            emit(dict(elapsed_s=round(now - start, 3), duration_s=round(end - now, 3), **reading))
            # Skip missed slots instead of polling in a burst after a timeout.
            tick += INTERVAL * (1 + int((end - tick) // INTERVAL))
        time.sleep(max(0, min(0.25, tick - time.monotonic(), deadline - time.monotonic())))
    emit(dict(event='window_ended' if accepted is not None else 'no_new_goodnight'))
    return accepted is not None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['read', 'watch'])
    args = parser.parse_args()
    if os.uname().nodename.lower() != 'nexus':
        parser.error('Run on Nexus')
    power = Power()
    config = power.plug_config()
    first = sample(config)
    if 'error' in first:
        import tinytuya
        host = (tinytuya.find_device(dev_id=config['device_id']) or {}).get('ip')
        if host and host != config['host']:
            config = {**config, 'host': host}
            first = sample(config)
    print(json.dumps(first), flush=True)
    if 'error' in first:
        return 1
    if args.action == 'read':
        return 0
    directory = power.directory / 'syra-meter'
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / f'{time.time_ns()}.jsonl'
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w') as trace:
        def emit(row):
            print(json.dumps(dict(unix_s=time.time(), **row)), file=trace, flush=True)

        previous = goodnight(power.read())
        print(f'Armed trace {path}', flush=True)
        return 0 if watch(power, config, emit, previous) else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        sys.exit(f'Meter stopped ({type(exc).__name__}). Check the plug and trace locally.')
