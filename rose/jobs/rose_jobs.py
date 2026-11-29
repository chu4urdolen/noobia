#!/usr/bin/env python3
"""Rose's background jobs (backlog R06): start now, hear the result later.

The rose_job tool sends one JSON object on stdin:

    {"action": "start",  "job": "net_check", "job_id": null}
    {"action": "status", "job": null, "job_id": "job-20261129-221500-ab12"}
    {"action": "list",   "job": null, "job_id": null}

``start`` returns a job id at once and runs the job in a detached process.
When it ends, the result goes into Rose's durable inbox as kind ``tool``
(source ``job``), so it reaches her as an observation with the job id, even
if she has moved on to other things. Jobs are read-only diagnostics with a
hard time limit; nothing here actuates hardware.

State: ~/.local/state/rose-jobs/<job_id>.json (0600).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request

HERE = Path(__file__).resolve().parent
for extra in (HERE.parent / 'chatbot',):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

STATE = Path(os.environ.get('ROSE_JOBS_DIR',
             Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'rose-jobs'))
NEXUS = os.environ.get('ROSE_NEXUS_HOST', '192.168.100.106')
LIMIT_S = 90
MAX_RUNNING = 3


def run(argv, timeout=20):
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return done.returncode, (done.stdout + done.stderr).strip()
    except FileNotFoundError:
        return 127, argv[0] + ' not installed'
    except subprocess.TimeoutExpired:
        return 124, 'timed out after ' + str(timeout) + ' s'


def net_check():
    """Can Syra reach her gateway, Nexus, the internet and DNS?"""
    lines = []
    gw = run(['ip', 'route', 'show', 'default'])[1].split()
    gateway = gw[gw.index('via') + 1] if 'via' in gw else None
    for name, host in (('gateway', gateway), ('Nexus', NEXUS), ('internet 1.1.1.1', '1.1.1.1')):
        if not host:
            lines.append(f'{name}: no default route')
            continue
        code, out = run(['ping', '-c', '3', '-W', '2', host], timeout=15)
        summary = next((l for l in out.splitlines() if 'packet loss' in l), out[-120:])
        lines.append(f'{name} {host}: ' + summary.strip())
    try:
        socket.getaddrinfo('api.openai.com', 443)
        lines.append('DNS api.openai.com: resolves')
    except OSError as exc:
        lines.append(f'DNS api.openai.com: fails ({exc})')
    try:
        with urllib.request.urlopen(f'http://{NEXUS}:8080/health', timeout=5) as r:
            lines.append(f'Nexus inference health: HTTP {r.status}')
    except Exception as exc:  # noqa: BLE001 - any failure is the answer
        lines.append(f'Nexus inference health: {type(exc).__name__}')
    return '\n'.join(lines)


def disk_check():
    """How full is Syra's disk, and what is biggest in Rose's home?"""
    total, used, free = shutil.disk_usage(Path.home())
    lines = [f'disk: {free / 2**30:.1f} GiB free of {total / 2**30:.1f} GiB ({100 * free / total:.0f} percent)']
    code, out = run(['du', '-x', '-h', '-d', '1', str(Path.home())], timeout=60)
    biggest = sorted((l.split('\t') for l in out.splitlines() if '\t' in l),
                     key=lambda p: _size(p[0]), reverse=True)[1:6]
    lines += [f'  {size}\t{path}' for size, path in biggest]
    return '\n'.join(lines)


def _size(text):
    units = {'K': 1, 'M': 2**10, 'G': 2**20, 'T': 2**30}
    try:
        return float(text[:-1]) * units.get(text[-1], 1 / 1024) if text[-1] in units else float(text) / 1024
    except ValueError:
        return 0.0


JOBS = {'net_check': net_check, 'disk_check': disk_check}


def path_of(job_id):
    if not job_id or not job_id.startswith('job-') or '/' in job_id or len(job_id) > 64:
        raise ValueError('unknown job id')
    return STATE / (job_id + '.json')


def write(record):
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = path_of(record['job_id'])
    tmp = target.with_suffix('.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(record, stream)
    os.replace(tmp, target)


def read(job_id):
    return json.loads(path_of(job_id).read_text())


def records():
    if not STATE.is_dir():
        return []
    found = []
    for p in sorted(STATE.glob('job-*.json')):
        try:
            found.append(json.loads(p.read_text()))
        except (OSError, ValueError):
            continue
    return found


def start(job, spawn=True):
    if job not in JOBS:
        raise ValueError('job must be one of ' + ', '.join(sorted(JOBS)))
    running = [r for r in records() if r['state'] == 'running' and time.time() - r['started'] < LIMIT_S * 2]
    if len(running) >= MAX_RUNNING:
        raise ValueError(f'{len(running)} jobs are already running; wait for one to finish')
    job_id = time.strftime('job-%Y%m%d-%H%M%S-') + secrets.token_hex(2)
    write({'job_id': job_id, 'job': job, 'state': 'running', 'started': time.time()})
    if spawn:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--run', job_id],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env=dict(os.environ))
    return {'ok': True, 'job_id': job_id, 'job': job, 'state': 'running',
            'note': 'The result will reach you later as an observation with this job id.'}


def execute(job_id, inbox_path=None):
    """Run in the detached child: do the job, record it, tell Rose once."""
    from inbox import DEFAULT_PATH, Inbox
    record = read(job_id)
    if record['state'] != 'running':
        return record                       # already finished: never report twice
    began = time.time()

    def too_long(*_):
        raise TimeoutError(f'stopped after the {LIMIT_S} s limit')
    previous = signal.signal(signal.SIGALRM, too_long)
    signal.alarm(LIMIT_S)
    try:
        output, state = JOBS[record['job']](), 'finished'
    except Exception as exc:  # noqa: BLE001 - a failed job is still a result
        output, state = f'{type(exc).__name__}: {exc}', 'failed'
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, previous)
    record.update(state=state, finished=time.time(), seconds=round(time.time() - began, 1),
                  output=output[:3000])
    write(record)
    text = (f"Background job {job_id} ({record['job']}) {state} after {record['seconds']} s:\n"
            + record['output'])
    Inbox(inbox_path or DEFAULT_PATH, recover=False).put(text[:8000], 'job', kind='tool')
    record['reported'] = True
    write(record)
    return record


def handle(request, spawn=True):
    action = request.get('action')
    if action == 'start':
        return start(request.get('job'), spawn=spawn)
    if action == 'status':
        record = read(request.get('job_id'))
        return {'ok': True, **{k: v for k, v in record.items() if k != 'started'}}
    if action == 'list':
        return {'ok': True, 'jobs': [{k: r.get(k) for k in ('job_id', 'job', 'state', 'seconds')}
                                     for r in records()[-10:]], 'available': sorted(JOBS)}
    raise ValueError('action must be start, status or list')


def main(argv):
    if len(argv) == 3 and argv[1] == '--run':
        execute(argv[2])
        return 0
    try:
        request = json.loads(sys.stdin.read() or '{}')
        print(json.dumps(handle(request)))
        return 0
    except (ValueError, OSError, KeyError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc) or type(exc).__name__}))
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
