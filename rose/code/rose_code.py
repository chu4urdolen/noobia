#!/usr/bin/env python3
"""Rose's coding route (backlog R08): ask Codex to write code, hear back later.

The rose_code tool sends one JSON object on stdin:

    {"action": "start",  "task": "Write a script that ...", "job_id": null}
    {"action": "status", "task": null, "job_id": "code-20261129-230000-ab12"}
    {"action": "stop",   "task": null, "job_id": "code-20261129-230000-ab12"}
    {"action": "list",   "task": null, "job_id": null}

``start`` returns a job id at once. A detached process runs Syra's Codex CLI
in Rose's own workspace ~/rose-code, a Git repository. Afterwards every change
is committed (``git log`` there is the record; ``git revert`` undoes a task)
and the result reaches Rose's inbox as a ``tool`` observation.

Her boundaries (Rose at Chiron, 2026-12-24): only her designated workspace,
ordinary resource limits, a record of what changes; no unrestricted shell, no
other inhabitants' private files, no credentials, no administration, no
deployment. So Codex and everything it runs stay in a room
(common/autonomy/room.py) that holds the system's programs and the workspace
and nothing else. It thinks only on Nexus, through a gate that keeps the key
outside; when Nexus does not answer, the job fails and says so. The ChatGPT
login is not used: it would have to lie in the room.

One coding job at a time, at most LIMIT_S seconds.
State: ~/.local/state/rose-code/<job_id>.json (0600).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'chatbot'))
for shared in (HERE.parents[1] / 'common/autonomy', Path('/noobia/common/autonomy')):     # Nexus and Syra lay out Rose's folder differently
    if (shared / 'room.py').is_file():
        sys.path.insert(0, str(shared))
        break
from room import INSIDE_PORT, Brain, Room, missing  # noqa: E402

HOME = Path.home()
STATE = Path(os.environ.get('ROSE_CODE_STATE',
             Path(os.environ.get('XDG_STATE_HOME', HOME / '.local/state')) / 'rose-code'))
WORKSPACE = Path(os.environ.get('ROSE_CODE_WORKSPACE', HOME / 'rose-code'))
CODEX = os.environ.get('ROSE_CODEX_BIN') or shutil.which('codex') or '/usr/local/bin/codex'
NEXUS_URL = os.environ.get('ROSE_NEXUS_URL', 'http://192.168.100.106:8080')
NEXUS_KEY = Path(os.environ.get('ROSE_NEXUS_KEY', HOME / '.config/rose-chat/nexus.key'))
NEXUS_MODEL = 'qwen3.8-27b'
PART = 7900
LIMIT_S = int(os.environ.get('ROSE_CODE_LIMIT_S', '900'))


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
    """Git too runs in a room, without a mind: what Codex left in the workspace is never trusted outside one."""
    done = Room(WORKSPACE, git=True, workspace_mb=10 ** 6).run(
        ['git', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'safe.directory=/work', *args], limit_s=60)
    if check and done.code:
        raise RuntimeError(f'git {args[0]}: {done.ended or done.output.strip()[-300:]}')
    return done.output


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


def inner_repositories():
    """A Git repository made inside the workspace brings its own configuration, so it is not touched and not recorded."""
    return [os.path.relpath(os.path.join(folder, name), WORKSPACE)
            for folder, folders, files in os.walk(WORKSPACE) for name in folders + files
            if name.lower() == '.git' and Path(folder) != WORKSPACE]


def drop_outside_links():
    """A link to a place outside the workspace is harmless in the room, where that place does not exist. Outside, whoever reads the
    workspace would follow it, perhaps to a key (Banshee). The link goes; what it points to is not touched."""
    dropped, home = [], os.path.realpath(WORKSPACE)
    for folder, folders, files in os.walk(WORKSPACE):
        if folder == str(WORKSPACE):
            folders[:] = [name for name in folders if name != '.git']
        for name in folders + files:
            path = os.path.join(folder, name)
            if os.path.islink(path):
                target = os.readlink(path)
                if os.path.isabs(target) or not (os.path.realpath(path) + '/').startswith(home + '/'):
                    os.unlink(path)
                    dropped.append(f'{os.path.relpath(path, WORKSPACE)} -> {target}')
    return dropped


def nexus_available():
    if not NEXUS_KEY.is_file():
        return False
    try:
        with urllib.request.urlopen(NEXUS_URL + '/health', timeout=3) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def codex_command(task):
    # The room is the sandbox. Codex's own one cannot be built inside it, and would add nothing.
    return [CODEX, 'exec', '--cd', '/work', '--dangerously-bypass-approvals-and-sandbox',
            '-c', 'model_provider=nexus',
            '-c', 'model_providers.nexus={name="Nexus",base_url="http://127.0.0.1:' + str(INSIDE_PORT) + '/v1",wire_api="responses"}',
            '-m', NEXUS_MODEL, '--', task]


def start(task, spawn=True):
    task = (task or '').strip()
    if not task:
        raise ValueError('task must not be empty')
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
            'note': 'Codex works in ~/rose-code and sees nothing else; action stop ends it; the result reaches you later as an observation with this id.'}


def execute(job_id, inbox_path=None, available=nexus_available):
    from inbox import DEFAULT_PATH, Inbox
    record = read(job_id)
    if record['state'] != 'running':
        return record                                   # never run or report twice
    began = time.time()
    record.update(exit_code=None, changed=[], commit=None)
    try:
        if missing():
            raise RuntimeError('no room can be built here (missing: ' + ', '.join(missing()) + '); nothing was run')
        if not available():
            raise RuntimeError('Nexus does not answer, and this tool thinks nowhere else; nothing was run')
        ensure_workspace()
        room = Room(WORKSPACE, brain=Brain(NEXUS_URL, NEXUS_KEY.read_text().strip()))
        stopped = path_of(job_id).with_suffix('.stop')
        done = room.run(codex_command(record['task']), limit_s=LIMIT_S, stop=stopped.exists)
        stopped.unlink(missing_ok=True)
        output = done.output + (f'\n{done.ended}' if done.ended else '')
        output = '\n' + output
        if '\ncodex\n' in output:                         # Codex's last answer, whole
            answer = output.rsplit('\ncodex\n', 1)[-1].split('\ntokens used')[0].strip()
        else:                                             # no answer: the end of its log
            answer = output.strip()[-1500:]
        if done.ended and done.ended not in answer:
            answer += '\n' + done.ended
        record.update(state='failed' if done.code else 'finished', exit_code=done.code, answer=answer)
        if done.ended == 'stopped on request':
            record['state'] = 'stopped'
        dropped = drop_outside_links()
        if dropped:
            answer += '\nLinks to places outside the workspace were taken away: ' + ', '.join(dropped)
            record['answer'] = answer
        inner = inner_repositories()
        if inner:
            record.update(state='failed', answer=answer + '\nNOT recorded: there is another Git repository inside the workspace ('
                          + ', '.join(inner[:5]) + '). Its files are still there.')
        else:
            git('add', '-A')
            changed = git('diff', '--cached', '--name-status').strip()
            if changed:
                git('commit', '-q', '-m', f'{job_id}: {record["task"].splitlines()[0][:60]}')
                record.update(changed=changed.splitlines(), commit=git('rev-parse', '--short', 'HEAD').strip())
    except Exception as exc:  # noqa: BLE001 - a failure is still a result
        record.update(state='failed', answer=(record.get('answer', '') + f'\n{type(exc).__name__}: {exc}').strip())
    record['seconds'] = round(time.time() - began, 1)
    write(record)
    text = (f"Coding job {job_id} {record['state']} after {record['seconds']} s.\n"
            f"Changed in ~/rose-code: {', '.join(record['changed']) or 'nothing'}"
            + (f" (commit {record['commit']})" if record['commit'] else '') + "\n" + record['answer'])
    inbox = Inbox(inbox_path or DEFAULT_PATH, recover=False)
    parts = [text[i:i + PART] for i in range(0, len(text), PART)]           # the inbox carries 8000 characters at once
    for n, part in enumerate(parts, 1):
        inbox.put(part if len(parts) == 1 else f'(part {n} of {len(parts)} about {job_id})\n{part}', 'code', kind='tool')
    record['reported'] = True
    write(record)
    return record


def stop(job_id):
    record = read(job_id)
    if record['state'] != 'running':
        return {'ok': True, 'job_id': job_id, 'state': record['state'], 'note': 'it had already ended'}
    path_of(job_id).with_suffix('.stop').touch(mode=0o600)
    return {'ok': True, 'job_id': job_id, 'state': 'stopping',
            'note': 'It ends within a second or two. What it had written so far stays in ~/rose-code and is recorded; the result still reaches you.'}


def handle(request, spawn=True):
    action = request.get('action')
    if action == 'start':
        return start(request.get('task'), spawn=spawn)
    if action == 'status':
        r = read(request.get('job_id'))
        return {'ok': True, **{k: v for k, v in r.items() if k != 'started'}}
    if action == 'list':
        return {'ok': True, 'jobs': [{k: r.get(k) for k in ('job_id', 'state', 'commit', 'seconds')}
                                     for r in records()[-10:]]}
    if action == 'stop':
        return stop(request.get('job_id'))
    raise ValueError('action must be start, status, stop or list')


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
