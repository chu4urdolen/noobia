#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Write your own small ESP32 LED program. draft saves your named steps and returns bytecode without touching the board. play borrows your watch slot once then verifies its return. stop ends a play early. check verifies the watch and recovers a halted loan once after a link loss. list shows your own drafts. Use iris_light_pattern_play for a simple blink without borrowing the slot.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["draft","list","play","stop","check"]},"name":{"type":"string","description":"Your short program name: letters, digits, _ or -"},"steps":{"type":"array","description":"Your draft: rows [red,green,blue,milliseconds], RGB 0..64, each wait 250..5000, total including repeats <=12000 ms.","items":{"type":"array","items":{"type":"integer"}}},"repeats":{"type":"integer","minimum":1,"maximum":3},"tap":{"type":"boolean","description":"Only on play: explicitly choose one quiet tap just before starting. Default silent."}},"required":["action"],"additionalProperties":false},"timeout":60}
"""A bounded colour language for Iris. Never assemble arbitrary calls or jumps here."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import time

import iris_sound
import iris_vm_sequence as vm

STORE = Path.home() / 'iris-noobia' / 'vm-drafts'
# This exact original has a legacy native. Never grant that native to new programs.
WATCH = 'police_on_all'
WATCH_HASH = 'f25ced2738fd1668ad29d17632a5a75aaf60f65320743f36da23be8847bcf06e'


def assemble(steps, repeats):
    if type(repeats) is not int or not 1 <= repeats <= 3 or not isinstance(steps, list) or not 1 <= len(steps) <= 24:
        raise ValueError('Use 1..24 steps and 1..3 repeats')
    code = bytearray()
    duration = 0
    for row in steps * repeats:
        if not isinstance(row, list) or len(row) != 4 or any(type(v) is not int for v in row):
            raise ValueError('Each step must be [red,green,blue,ms]')
        r, g, b, ms = row
        if not all(0 <= c <= 64 for c in (r, g, b)) or not 250 <= ms <= 5000:
            raise ValueError('Dim RGB 0..64 and waits of 250..5000 ms only')
        for reg, value in enumerate((r, g, b)):
            code.extend(struct.pack('<BBi', 1, reg, value))
        code.extend(bytes([0x20, 7, 130, 0, 3, 0, 1, 2]))
        duration += ms
        code.extend(struct.pack('<BH', 0x21, ms))
    code.extend(bytes([1, 0, 0, 0, 0, 0, 0x20, 7, 130, 0, 3, 0, 0, 0, 0]))  # dark, HALT
    if duration > 12000:
        raise ValueError('12 seconds maximum including repeats')
    vm.validate_vm_bytecode(code)
    return bytes(code), duration


def checked(command):
    reply = vm.broker_call(command, timeout=1.5)
    if not reply.startswith('OK'):
        raise RuntimeError(f'{command.split()[0]} failed: {reply[:120]}')
    return reply


def runtime_bytes():
    data = vm._read_sd_path('/programs/runtime_last.nvm', call_fn=checked, retry_delays=())
    if not data:
        raise RuntimeError('No saved runtime')
    return data


def watch_bytes():
    data = runtime_bytes()
    if hashlib.sha256(data).hexdigest() != WATCH_HASH:
        raise RuntimeError('Watch changed. Check the new return program before borrowing the slot.')
    return data


def backup():
    data = vm.read_saved_program(WATCH, call_fn=checked, retry_delays=())[0]
    if hashlib.sha256(data).hexdigest() != WATCH_HASH:
        raise RuntimeError('Backup differs from watch')
    return data


def verify_watch():
    status = checked('STATUS')
    if 'state=WAITING ' not in status or 'bytes=138 ' not in status:
        raise RuntimeError('Watch unconfirmed: ' + status)
    if 'autorun=1' not in checked('CALL VM_LAST_STATUS'):
        raise RuntimeError('Watch autorun unconfirmed')
    watch_bytes()
    return status


def restore(marker):
    # Load the bytes we actually verified. A failed light command cannot strand the VM.
    original = backup()
    checked('STOP')
    try:
        checked('CALL LED_RGB 0 0 0')
    finally:
        checked('LOAD ' + original.hex())
        checked('RUN')
        time.sleep(.35)
        status = verify_watch()
        marker.unlink()
    return status


def check_watch(marker):
    """Only our pending loan authorizes recovery. Never replace a stranger or replay effects."""
    if not marker.exists():
        return {'watch': verify_watch()}
    status = checked('STATUS')
    current = hashlib.sha256(runtime_bytes()).hexdigest()
    if current == WATCH_HASH and 'state=WAITING ' in status:
        status = verify_watch()
        marker.unlink()
        return {'watch': status}
    if current not in (WATCH_HASH, marker.read_text()) or not any(
            'state=' + state + ' ' in status for state in ('HALTED', 'STOPPED', 'READY')):
        raise RuntimeError('Unrecognized or active VM. Leave it alone and check status.')
    return {'recovered': True, 'watch': restore(marker)}


def perform(code, duration, tap, stop):
    # A previous interruption gets a quiet return, never another play.
    marker = stop.parent/'pending'
    if marker.exists():
        return {**check_watch(marker), 'played': False, 'reason': 'Previous loan checked. Staying quiet.'}
    if 'running=0 ' not in checked('CALL SEQUENCE_STATUS'):
        raise RuntimeError('Light pattern busy')
    backup()
    verify_watch()
    if tap:
        iris_sound.play('tap')
    with marker.open('x') as pending:
        pending.write(hashlib.sha256(code).hexdigest())
        pending.flush()
        os.fsync(pending.fileno())
    try:
        checked('STOP')
        checked('LOAD ' + code.hex())
        checked('RUN')
        start = time.monotonic()
        states = []
        while True:
            status = checked('STATUS')
            if f'bytes={len(code)} ' not in status:
                raise RuntimeError('Unexpected VM size')
            states.append(status.split(' regs=')[0])
            if 'state=HALTED ' in status or stop.exists():
                break
            if 'state=WAITING ' not in status and 'state=RUNNING ' not in status:
                raise RuntimeError(status)
            if time.monotonic() - start > duration/1000 + 1.5:
                raise RuntimeError('Program exceeded its time')
            time.sleep(.25)
    finally:
        try:
            restored = restore(marker)
        except Exception as exc:
            raise RuntimeError(f'WATCH RETURN UNCERTAIN: {exc}. Use iris_vm_write check when connected.') from exc
    return {'ok': True, 'trace': list(dict.fromkeys(states)), 'watch': restored,
            'stopped_early': stop.exists(), 'watch_sha256': WATCH_HASH, 'tap': tap}


def handle(req, root=STORE):
    action = req['action']
    root.mkdir(exist_ok=True, mode=0o700)
    if action == 'list':
        return {'names': sorted(p.stem for p in root.glob('*.json'))}
    stop = root/'stop'
    if action == 'stop':
        stop.touch()
        return {'stop_requested': True}
    name = req.get('name', 'check')
    if not isinstance(name, str) or not vm.NAME_RE.fullmatch(name):
        raise ValueError('Choose a short filename without spaces')
    path = root/(name+'.json')
    with (root/'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if action == 'check':
            return check_watch(root/'pending')
        if action == 'draft':
            if 'tap' in req:
                raise ValueError('Choose tap only at play time')
            source = dict(steps=req['steps'], repeats=req.get('repeats', 1))
            code, ms = assemble(source['steps'], source['repeats'])
            tmp = root/(name+'.tmp')
            tmp.write_text(json.dumps(source))
            tmp.replace(path)
            return {'name': name, 'hex': code.hex(), 'ms': ms, **source}
        if action == 'play':
            source = json.loads(path.read_text())
            code, ms = assemble(source['steps'], source['repeats'])
            stop.unlink(missing_ok=True)
            tap = req.get('tap', False)
            if type(tap) is not bool:
                raise ValueError('tap must be boolean')
            return perform(code, ms, tap, stop)
        raise ValueError('Unknown action')


if __name__ == '__main__':
    try:
        print(json.dumps(handle(json.load(sys.stdin))))
    except Exception as error:
        print(json.dumps({'ok': False, 'error': str(error)}))
