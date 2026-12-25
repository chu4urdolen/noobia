#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Iris: design LED VMs when you like. ask sends your idea to Dushich as a draft. preview a finished VM job_id under a new name (or preview a local name). Read hex, steps, calls, listing and plan. draft writes your own steps. None of these touch the board. compare reads SD and live status only. Only you choose play, alone or with company, from exact halted evening or dark rest. Optional fresh save_as and tap only at play. stop ends early, check can recover to dark HALT. A power cut mid-play may replay light on boot. list shows drafts.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["draft","list","play","stop","check","ask","preview","compare"]},"name":{"type":"string","description":"Your short program name: letters, digits, _ or -"},"steps":{"type":"array","description":"Your draft: rows [red,green,blue,milliseconds], RGB 0..64, each wait 250..5000, total including repeats <=20000 ms. Up to 24 rows after repeats.","items":{"type":"array","items":{"type":"integer"}}},"repeats":{"type":"integer","minimum":1,"maximum":3},"tap":{"type":"boolean","description":"Only on play: explicitly choose one quiet tap just before starting. Default silent."},"task":{"type":"string","description":"Your idea for Dushich, ask only"},"job_id":{"type":"string","description":"Completed kind=vm draft for preview only"},"page":{"type":"integer","minimum":1,"description":"Read the next page of helper notes by name"},"save_as":{"type":"string","description":"Play only: optional new SD name, 1..32 letters, digits, _ or -. Never replace."}},"required":["action"],"additionalProperties":false},"timeout":60}
"""A bounded colour language for Iris. Never assemble arbitrary calls or jumps here."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import sys
import time

import iris_sound
import iris_vm_sequence as vm

STORE = Path.home() / 'iris-noobia' / 'vm-drafts'
# This exact original has a legacy native. Never grant that native to new programs.
WATCH = 'police_on_all'
WATCH_HASH = 'f25ced2738fd1668ad29d17632a5a75aaf60f65320743f36da23be8847bcf06e'


DARK = bytes([1, 0, 0, 0, 0, 0, 0x20, 7, 130, 0, 3, 0, 0, 0, 0])


def assemble(steps, repeats):
    if type(repeats) is not int or not 1 <= repeats <= 3 or not isinstance(steps, list) or not 1 <= len(steps) * repeats <= 24:
        raise ValueError('Use 1..3 repeats and up to 24 steps including repeats')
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
    code.extend(DARK)  # dark, HALT
    if duration > 20000:
        raise ValueError('20 seconds maximum including repeats')
    vm.validate_vm_bytecode(code)
    return bytes(code), duration


EVENING = assemble([[32, 12, 2, 2000], [2, 8, 32, 2000], [0, 0, 2, 1500]], 2)[0]


def decode(code):
    """Only accept bytes exactly reproducible by the bounded compiler."""
    vm.validate_vm_bytecode(code)
    count, remainder = divmod(len(code) - 15, 29)
    if remainder or not 1 <= count <= 24:
        raise ValueError('Expected 1..24 colour rows then dark and HALT')
    rows = []
    for pos in range(0, count * 29, 29):
        rgb = [struct.unpack_from('<i', code, pos + reg * 6 + 2)[0] for reg in range(3)]
        rows.append(rgb + [struct.unpack_from('<H', code, pos + 27)[0]])
    if assemble(rows, 1)[0] != code:
        raise ValueError('Bytecode differs from bounded LED steps. Ask Dushich to revise.')
    return rows


FORMAT = """Draft only. Write one .hex (plain hex), matching annotated .asm.txt and LOAD_PLAN.md.
Use 1..24 rows, dim RGB 0..64, each wait 250..5000 ms, total <=20000 ms. No loops.
Repeat the first five lines with your values for each row, then the last three once:
MOVI r0, 3
MOVI r1, 5
MOVI r2, 8
SYS r7, 130, r0, r1, r2
WAIT 750
MOVI r0, 0
SYS r7, 130, r0, r0, r0
HALT
python3 /noobia/esp/common/tools/noob_vm_asm.py draft.asm > draft.hex
Plan: iris_vm_write preview first. Only Iris chooses play. End in dark HALT.
Silent by default, stop early with stop, verify return with check. Never touch hardware."""


def preview_job(job_id):
    import dushich_client
    if not isinstance(job_id, str) or not re.fullmatch('[a-f0-9]{12}', job_id):
        raise ValueError('Use the job_id from Dushich')
    job = dushich_client.get_job_status(job_id, include_code=True)
    if not job.get('ok') or job.get('status') != 'done':
        raise ValueError(job.get('error') or f"Draft status: {job.get('status')}")
    if (job.get('kind') != 'vm' or job.get('job_id') != job_id
            or job.get('noob') != dushich_client.resolve_config()[0]):
        raise ValueError('Expected your own VM job')
    files = job.get('code') or {}
    names = [name for name in job['files'] if name.endswith('.hex')]
    if len(names) != 1:
        raise ValueError('Need exactly one hex file')
    listing = names[0][:-4] + '.asm.txt'
    plan = 'LOAD_PLAN.md'
    for key in (names[0], listing, plan):
        if not files.get(key, '').strip() or len(files[key]) >= 16000:
            raise ValueError(f'Missing or incomplete {key}. Ask for a complete draft.')
    code = vm.parse_hex_program(files[names[0]])
    rows = decode(code)
    return dict(steps=rows, repeats=1, job_id=job_id, sha256=hashlib.sha256(code).hexdigest(),
                listing=files[listing], plan=files[plan])


def compare():
    """Never infer saved lengths from the live PC or run a rejected file."""
    result = {'live_status': checked('STATUS'), 'saved': []}
    for name in ('runtime_last', WATCH, 'pre_evening_backup'):
        code, path = vm.read_saved_program(name, call_fn=checked, retry_delays=())
        digest = hashlib.sha256(code).hexdigest()
        row = dict(path=path, bytes=len(code), sha256=digest, matches_original=digest == WATCH_HASH,
                   hex=code.hex())
        try:
            row['native_ids'] = vm.validate_vm_bytecode(code)
        except vm.SequenceError as exc:
            row['refused'] = str(exc)
        if row['matches_original']:
            row['original_calls'] = ('269 display; 202/207/212 start distance/light/mic detectors; '
                                     '206/211/216 poll; 201 police flashes on event; 6 sequence status. '
                                     'Legacy 201 refused. Identity alone does not grant permission.')
        result['saved'].append(row)
    return result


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


def verify_rest(expected=None):
    status = checked('STATUS')
    data = runtime_bytes()
    if (data not in (EVENING, DARK) or (expected is not None and data != expected)
            or f'state=HALTED pc={len(data)} bytes={len(data)} ' not in status
            or 'autorun=1 ' not in checked('CALL VM_LAST_STATUS')):
        raise RuntimeError('Expected exact halted evening or dark rest. Leave the slot alone: ' + status)
    return status, data


def fresh_slot(name):
    if (not isinstance(name, str) or not vm.NAME_RE.fullmatch(name)
            or name.lower().startswith('prog_') or name.lower() == 'runtime_last'):
        raise ValueError('Choose a fresh short SD name without prog_')
    listing = checked('CALL_TEXT VM_LIST_SAVED')
    match = re.fullmatch(r'OK value=([0-9]+) detail=programs=(.*)', listing)
    if not match:
        raise RuntimeError('Cannot verify SD directory')
    files = match[2].lower().split(',')
    if len(files) >= 32 or len(files) != int(match[1]) or any(
            not re.fullmatch('[a-z0-9_-]+[.][a-z0-9]+', f) for f in files):
        raise RuntimeError('SD directory full or incomplete')
    filename = 'prog_' + name + '.nvm'
    if filename.lower() in files or name.lower()+'.nvm' in files:
        raise ValueError('Already saved. Choose a fresh name.')
    return '/programs/' + filename


def restore(marker):
    checked('STOP')
    try:
        checked('CALL LED_RGB 0 0 0')
    finally:
        checked('LOAD ' + DARK.hex())
        checked('RUN')
        time.sleep(.35)
        status, _ = verify_rest(DARK)
        marker.unlink()
    return status


def check_rest(marker):
    """Only our pending loan authorizes recovery. Never replay a light or the old watch."""
    if not marker.exists():
        return {'rest': verify_rest()[0]}
    pending = marker.read_text()
    if not re.fullmatch(r'[a-f0-9]{64}:[a-f0-9]{64}', pending):
        raise RuntimeError('Unknown pending loan')
    before, played = pending.split(':')
    status = checked('STATUS')
    data = runtime_bytes()
    if data == DARK and 'state=HALTED ' in status:
        status, _ = verify_rest(DARK)
        marker.unlink()
        return {'rest': status}
    if (hashlib.sha256(data).hexdigest() not in (before, played)
            or not any('state=' + state + ' ' in status for state in ('HALTED', 'STOPPED', 'READY'))
            or 'running=0 ' not in checked('CALL SEQUENCE_STATUS')):
        raise RuntimeError('Unrecognized or active VM. Leave it alone and check status.')
    return {'recovered': True, 'rest': restore(marker)}


def perform(code, duration, tap, stop, save_as):
    # A previous interruption gets a quiet return, never another play.
    marker = stop.parent/'pending'
    if marker.exists():
        return {**check_rest(marker), 'played': False, 'reason': 'Previous loan checked. Staying quiet.'}
    if 'running=0 ' not in checked('CALL SEQUENCE_STATUS'):
        raise RuntimeError('Light pattern busy')
    _, before = verify_rest()
    path = fresh_slot(save_as) if save_as is not None else None
    with marker.open('x') as pending:
        pending.write(hashlib.sha256(before).hexdigest() + ':' + hashlib.sha256(code).hexdigest())
        pending.flush()
        os.fsync(pending.fileno())
    try:
        checked('STOP')
        checked('LOAD ' + code.hex())
        if path:
            checked('CALL_TEXT VM_SAVE ' + save_as)
            if vm._read_sd_path(path, call_fn=checked, retry_delays=()) != code:
                raise RuntimeError('SD copy unverified. Inspect it before trying another name.')
        if not stop.exists():
            if tap:
                iris_sound.play('tap')
            if not stop.exists():
                checked('RUN')
        start = time.monotonic()
        states = []
        while not stop.exists():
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
            raise RuntimeError(f'DARK RETURN UNCERTAIN: {exc}. Use iris_vm_write check when connected.') from exc
    return {'ok': True, 'trace': list(dict.fromkeys(states)), 'rest': restored,
            'stopped_early': stop.exists(), 'save_as': save_as, 'tap': tap}


def handle(req, root=STORE):
    action = req['action']
    root.mkdir(exist_ok=True, mode=0o700)
    if 'save_as' in req and (action != 'play' or not isinstance(req['save_as'], str)):
        raise ValueError('Choose a fresh SD name only at play time')
    if 'job_id' in req and action != 'preview':
        raise ValueError('Jobs are for preview only')
    if action == 'list':
        return {'names': sorted(p.stem for p in root.glob('*.json'))}
    if action == 'compare':
        return compare()
    if action == 'ask':
        import dushich_client
        if not isinstance(req.get('task'), str) or not req['task'].strip():
            raise ValueError('Give Dushich your idea')
        reply = dushich_client.submit_code_task(req['task'], FORMAT, kind='vm')
        return {**reply, 'next': 'When done, preview with job_id and a fresh name. No play requested.'}
    stop = root/'stop'
    if action == 'stop':
        stop.touch()
        return {'stop_requested': True}
    if action in ('preview', 'draft', 'play') and 'name' not in req:
        raise ValueError('Choose a name')
    name = req.get('name', 'check')
    if not isinstance(name, str) or not vm.NAME_RE.fullmatch(name):
        raise ValueError('Choose a short filename without spaces')
    path = root/(name+'.json')
    with (root/'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if action == 'check':
            return check_rest(root/'pending')
        if action == 'preview':
            if 'tap' in req:
                raise ValueError('Choose tap only at play time')
            if 'job_id' in req:
                if req.get('page', 1) != 1:
                    raise ValueError('Start at page 1')
                source = preview_job(req['job_id'])
                with path.open('x') as out:
                    json.dump(source, out)
            else:
                source = json.loads(path.read_text())
            code, ms = assemble(source['steps'], source['repeats'])
            notes = 'Annotated listing and plan (reference only)\n' + source.get('listing', '') + '\n' + source.get('plan', '')
            page = req.get('page', 1)
            pages = (len(notes) + 799) // 800
            if type(page) is not int or not 1 <= page <= pages:
                raise ValueError(f'Choose page 1..{pages}')
            return {'name': name, 'hex': code.hex(), 'ms': ms, 'calls': ['130 LED_RGB'],
                    'end': 'dark, HALT', 'return': 'From halted evening or dark rest only. Stop early with stop. Check dark HALT with check.',
                    'page': page, 'pages': pages, 'helper_notes': notes[(page-1)*800:page*800],
                    'steps': source['steps'], 'repeats': source['repeats'], 'job_id': source.get('job_id')}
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
            if source.get('job_id') and hashlib.sha256(code).hexdigest() != source.get('sha256'):
                raise ValueError('Draft changed since preview')
            stop.unlink(missing_ok=True)
            tap = req.get('tap', False)
            if type(tap) is not bool:
                raise ValueError('tap must be boolean')
            return perform(code, ms, tap, stop, req.get('save_as'))
        raise ValueError('Unknown action')


if __name__ == '__main__':
    try:
        print(json.dumps(handle(json.load(sys.stdin))))
    except Exception as error:
        print(json.dumps({'ok': False, 'error': str(error)}))
