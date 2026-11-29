#!/usr/bin/env python3
"""Rose's coding route (backlog R08): ask Codex to write code, hear back later.

The rose_code tool sends one JSON object on stdin:

    {"action": "start",  "task": "Write a script that ...", "job_id": null}
    {"action": "status", "task": null, "job_id": "code-20261129-230000-ab12"}
    {"action": "list",   "task": null, "job_id": null}

``start`` returns a job id at once. A detached process runs Syra's Codex CLI
in Rose's own workspace ~/rose-code (a Git repository) with the
``workspace-write`` sandbox: it can change files only there. Thinking follows
Noobia's rule (Tom, 2026-11-29): Qwen on Nexus when Nexus answers, otherwise
the ChatGPT login Codex already has. Afterwards every change is committed
(``git log`` in ~/rose-code is the history; ``git revert`` undoes a task) and
the result reaches Rose's inbox as a ``tool`` observation with the job id,
the model used and the changed files. Nothing is deployed: putting code to
use goes through her other tools (e.g. rose_reflex).

One coding job at a time, at most LIMIT_S seconds.
State: ~/.local/state/rose-code/<job_id>.json (0600).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import subprocess
import sys
import time
import urllib.request

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'chatbot'))

HOME = Path.home()
STATE = Path(os.environ.get('ROSE_CODE_STATE',
             Path(os.environ.get('XDG_STATE_HOME', HOME / '.local/state')) / 'rose-code'))
WORKSPACE = Path(os.environ.get('ROSE_CODE_WORKSPACE', HOME / 'rose-code'))
CODEX = os.environ.get('ROSE_CODEX_BIN') or shutil.which('codex') or '/usr/local/bin/codex'
NEXUS_URL = os.environ.get('ROSE_NEXUS_URL', 'http://192.168.100.106:8080')
NEXUS_KEY = Path(os.environ.get('ROSE_NEXUS_KEY', HOME / '.config/rose-chat/nexus.key'))
NEXUS_MODEL = 'qwen3.8-27b'
LIMIT_S = int(os.environ.get('ROSE_CODE_LIMIT_S', '900'))
MAX_TASK = 4000


def path_of(job_id):
    if not isinstance(job_id, str) or not job_id.startswith('code-') or '/' in job_id or len(job_id) > 64:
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
    for p in sorted(STATE.glob('code-*.json')):
        try:
            found.append(json.loads(p.read_text()))
        except (OSError, ValueError):
            pass
    return found


def git(*args, check=True):
    return subprocess.run(['git', '-C', str(WORKSPACE), *args], capture_output=True, text=True,
                          timeout=30, check=check)


def ensure_workspace():
    if not (WORKSPACE / '.git').is_dir():
        WORKSPACE.mkdir(mode=0o700, parents=True, exist_ok=True)
        git('init', '-q')
        git('config', 'user.name', 'Rose')
        git('config', 'user.email', 'rose@syra.noobia.invalid')
        (WORKSPACE / 'README.md').write_text('# Rose\'s code\n\nWritten through the rose_code tool. '
                                             'Each task is one commit.\n')
        git('add', '-A')
        git('commit', '-q', '-m', 'Rose\'s workspace')


def nexus_available():
    if not NEXUS_KEY.is_file():
        return False
    try:
        with urllib.request.urlopen(NEXUS_URL + '/health', timeout=3) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def codex_command(task, backend):
    cmd = [CODEX, 'exec', '--cd', str(WORKSPACE), '--sandbox', 'workspace-write']
    if backend == 'nexus':
        cmd += ['-c', 'model_provider=nexus',
                '-c', ('model_providers.nexus={name="Nexus",base_url="' + NEXUS_URL + '/v1",'
                       'env_key="NEXUS_INFERENCE_KEY",wire_api="responses"}'),
                '-m', NEXUS_MODEL]
    return cmd + [task]


def start(task, spawn=True):
    task = (task or '').strip()
    if not task or len(task) > MAX_TASK:
        raise ValueError(f'task must be 1..{MAX_TASK} characters')
    running = [r for r in records() if r['state'] == 'running' and time.time() - r['started'] < LIMIT_S + 120]
    if running:
        raise ValueError(f'{running[0]["job_id"]} is still running: one coding job at a time')
    job_id = time.strftime('code-%Y%m%d-%H%M%S-') + secrets.token_hex(2)
    write({'job_id': job_id, 'task': task, 'state': 'running', 'started': time.time()})
    if spawn:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--run', job_id],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    return {'ok': True, 'job_id': job_id, 'state': 'running',
            'note': 'Codex works in ~/rose-code; the result reaches you later as an observation with this id.'}


def execute(job_id, inbox_path=None, available=nexus_available):
    from inbox import DEFAULT_PATH, Inbox
    record = read(job_id)
    if record['state'] != 'running':
        return record                                   # never run or report twice
    began = time.time()
    try:
        ensure_workspace()
        backend = 'nexus' if available() else 'chatgpt'
        env = dict(os.environ)
        if backend == 'nexus':
            env['NEXUS_INFERENCE_KEY'] = NEXUS_KEY.read_text().strip()
        proc = subprocess.Popen(codex_command(record['task'], backend), cwd=str(WORKSPACE), env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, start_new_session=True)
        try:
            output, _ = proc.communicate(timeout=LIMIT_S)
            code = proc.returncode
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            output, code = (proc.communicate()[0] or '') + f'\nstopped after the {LIMIT_S} s limit', 124
        git('add', '-A')
        changed = git('diff', '--cached', '--name-status').stdout.strip()
        if changed:
            git('commit', '-q', '-m', f'{job_id}: {record["task"].splitlines()[0][:60]}')
        commit = git('rev-parse', '--short', 'HEAD').stdout.strip() if changed else None
        final = output.rsplit('\ncodex\n', 1)[-1] if '\ncodex\n' in output else output
        answer = final.split('\ntokens used')[0].strip()[-1500:]   # Codex's last answer only
        record.update(state='finished' if code == 0 else 'failed', exit_code=code, backend=backend,
                      changed=changed.splitlines(), commit=commit, answer=answer)
    except Exception as exc:  # noqa: BLE001 - a failure is still a result
        record.update(state='failed', exit_code=None, backend=None, changed=[], commit=None,
                      answer=f'{type(exc).__name__}: {exc}')
    record['seconds'] = round(time.time() - began, 1)
    write(record)
    text = (f"Coding job {job_id} {record['state']} after {record['seconds']} s on {record['backend']}.\n"
            f"Changed in ~/rose-code: {', '.join(record['changed']) or 'nothing'}"
            + (f" (commit {record['commit']})" if record['commit'] else '') + "\n" + record['answer'])
    Inbox(inbox_path or DEFAULT_PATH, recover=False).put(text[:8000], 'code', kind='tool')
    record['reported'] = True
    write(record)
    return record


def handle(request, spawn=True):
    action = request.get('action')
    if action == 'start':
        return start(request.get('task'), spawn=spawn)
    if action == 'status':
        r = read(request.get('job_id'))
        return {'ok': True, **{k: v for k, v in r.items() if k != 'started'}}
    if action == 'list':
        return {'ok': True, 'jobs': [{k: r.get(k) for k in ('job_id', 'state', 'backend', 'commit', 'seconds')}
                                     for r in records()[-10:]]}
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
