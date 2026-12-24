#!/usr/bin/env python3
"""Rose's reflexes (backlog R08): small scripts that fire on sense lines
without any model, which Rose writes, tests, changes and removes herself.

The rose_reflex tool sends one JSON object on stdin:

    {"action": "create", "name": "door-glow", "pattern": "usb device\\\\.attached",
     "example": "NOOBIA P1 usb device.attached device=microphone",
     "counter_example": "NOOBIA P1 usb device.detached device=microphone",
     "script": "#!/bin/sh\\n...", "description": "..."}
    {"action": "modify", ... same fields, a new version ...}
    {"action": "test", "name": "door-glow", "example": "<a sense line>"}   # match + dry run
    {"action": "enable" | "disable" | "remove" | "rollback" | "history", "name": "door-glow"}
    {"action": "list"}

Built on the shared common/autonomy/reflex/engine.py (rules, at most one run
per event, the cause=reflex loop guard); this layer adds names, versions,
validation, rollback and a Principle 10 script check. The runner is
reflexd.py. State: ~/.local/state/rose-reflex/ (0700).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
for extra in (NOOBIA, NOOBIA / 'common/autonomy'):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))
from common.autonomy.reflex.engine import ReflexEngine  # noqa: E402
from ranker import BACKREF_RE, NESTED_QUANT_RE  # noqa: E402

STATE = Path(os.environ.get('ROSE_REFLEX_DIR',
             Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'rose-reflex'))
NAME_RE = re.compile(r'^[a-z][a-z0-9-]{1,31}$')
MAX_PATTERN, MAX_SCRIPT, MAX_DESC = 200, 4000, 300
# Principle 10 and Tom's standing rule: a reflex never reboots, powers off,
# halts, or touches the plug that powers Syra. (Rose's shell can do more; a
# reflex runs unattended, so it must not.)
FORBIDDEN = re.compile(r'\b(?:reboot|poweroff|shutdown|halt|kexec|telinit|syra_plug|smartplug)\b'
                       r'|\binit\s+[06]\b'
                       r'|\bsystemctl\s+(?:--\S+\s+)*(?:reboot|poweroff|halt|kexec|suspend|hibernate)\b'
                       r'|\brm\s+-[a-z]*r[a-z]*\s+/(?:\s|$)', re.IGNORECASE)


class ReflexError(ValueError):
    pass


class Reflexes:
    def __init__(self, state=None):
        self.state = Path(state or STATE)
        previous = os.umask(0o077)
        try:
            (self.state / 'scripts').mkdir(mode=0o700, parents=True, exist_ok=True)
            self.engine = ReflexEngine(self.state / 'reflexes.db', noob_name='rose')
            with self.engine._get_connection() as conn:
                conn.execute('''CREATE TABLE IF NOT EXISTS rose_names (
                    name TEXT NOT NULL, version INTEGER NOT NULL, rule_id INTEGER NOT NULL,
                    created_at REAL NOT NULL, removed INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (name, version))''')
        finally:
            os.umask(previous)

    # -- validation ------------------------------------------------------
    @staticmethod
    def check(name, pattern, example, counter_example, script, description=''):
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise ReflexError('name: 2-32 characters, lowercase letters, digits and dashes')
        if not isinstance(pattern, str) or not pattern or len(pattern) > MAX_PATTERN:
            raise ReflexError(f'pattern: 1-{MAX_PATTERN} characters')
        if BACKREF_RE.search(pattern) or NESTED_QUANT_RE.search(pattern):
            raise ReflexError('pattern: no backreferences or nested quantifiers')
        try:
            compiled = re.compile(pattern)
        except re.error as exc:
            raise ReflexError(f'pattern does not compile: {exc}') from None
        for label, line in (('example', example), ('counter_example', counter_example)):
            if not isinstance(line, str) or not line.startswith('NOOBIA P'):
                raise ReflexError(f'{label}: give a full sense line, like NOOBIA P1 usb device.attached device=x')
        if not compiled.search(example):
            raise ReflexError('pattern does not match the example')
        if compiled.search(counter_example):
            raise ReflexError('pattern also matches the counter_example')
        if 'cause=reflex' in example:
            raise ReflexError('a reflex cannot fire on lines made by reflexes')
        if not isinstance(script, str) or not script.startswith('#!/bin/sh\n') or len(script) > MAX_SCRIPT:
            raise ReflexError(f'script: a /bin/sh script starting with #!/bin/sh, at most {MAX_SCRIPT} characters')
        hit = FORBIDDEN.search(script)
        if hit:
            raise ReflexError(f'script refused: "{hit.group(0)}" is never allowed in a reflex (Principle 10)')
        if len(description or '') > MAX_DESC:
            raise ReflexError(f'description: at most {MAX_DESC} characters')

    # -- registry ----------------------------------------------------------
    def _versions(self, name):
        with self.engine._get_connection() as conn:
            rows = conn.execute('''SELECT n.version, n.rule_id, n.removed, r.enabled, r.pattern, r.description,
                                   n.created_at FROM rose_names n JOIN reflexes r ON r.id = n.rule_id
                                   WHERE n.name = ? ORDER BY n.version''', (name,)).fetchall()
        return [dict(version=r[0], rule_id=r[1], removed=bool(r[2]), enabled=bool(r[3]), pattern=r[4],
                     description=r[5], created=time.strftime('%Y-%m-%d %H:%M', time.localtime(r[6])))
                for r in rows]

    def _need(self, name):
        versions = self._versions(name)
        if not versions or all(v['removed'] for v in versions):
            raise ReflexError(f'no reflex named {name}')
        return versions

    def _write_script(self, name, version, script):
        path = self.state / 'scripts' / f'{name}-v{version}.sh'
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700)   # versions are immutable
        with os.fdopen(fd, 'w') as stream:
            stream.write(script)
        return path

    def _add_version(self, name, pattern, script, description, enable=True):
        versions = self._versions(name)
        version = (versions[-1]['version'] + 1) if versions else 1
        path = self._write_script(name, version, script)
        rule_id = self.engine.add_rule(pattern, str(path), author='rose', description=f'{name} v{version}: {description}')
        with self.engine._get_connection() as conn:
            conn.execute('UPDATE reflexes SET version = ? WHERE id = ?', (version, rule_id))
            conn.execute('INSERT INTO rose_names (name, version, rule_id, created_at) VALUES (?, ?, ?, ?)',
                         (name, version, rule_id, time.time()))
        for v in versions:                                   # one live version per name
            self.engine.set_enabled(v['rule_id'], False)
        if not enable:
            self.engine.set_enabled(rule_id, False)
        return version

    def create(self, name, pattern, example, counter_example, script, description=''):
        self.check(name, pattern, example, counter_example, script, description)
        if any(not v['removed'] for v in self._versions(name)):
            raise ReflexError(f'{name} exists: use modify for a new version')
        version = self._add_version(name, pattern, script, description or '')
        return {'ok': True, 'name': name, 'version': version, 'enabled': True}

    def modify(self, name, pattern, example, counter_example, script, description=''):
        self._need(name)
        self.check(name, pattern, example, counter_example, script, description)
        version = self._add_version(name, pattern, script, description or '')
        return {'ok': True, 'name': name, 'version': version, 'enabled': True,
                'note': 'the previous version is kept; rollback restores it'}

    def set_enabled(self, name, enabled):
        versions = self._need(name)
        live = [v for v in versions if not v['removed']][-1]
        self.engine.set_enabled(live['rule_id'], enabled)
        return {'ok': True, 'name': name, 'version': live['version'], 'enabled': enabled}

    def rollback(self, name):
        versions = [v for v in self._need(name) if not v['removed']]
        if len(versions) < 2:
            raise ReflexError(f'{name} has no earlier version')
        current, previous = versions[-1], versions[-2]
        with self.engine._get_connection() as conn:
            conn.execute('UPDATE rose_names SET removed = 1 WHERE name = ? AND version = ?', (name, current['version']))
        self.engine.set_enabled(current['rule_id'], False)
        self.engine.set_enabled(previous['rule_id'], True)
        return {'ok': True, 'name': name, 'version': previous['version'], 'enabled': True,
                'retired_version': current['version']}

    def remove(self, name):
        versions = self._need(name)
        with self.engine._get_connection() as conn:
            conn.execute('UPDATE rose_names SET removed = 1 WHERE name = ?', (name,))
        for v in versions:
            self.engine.set_enabled(v['rule_id'], False)
        return {'ok': True, 'name': name, 'removed': True, 'note': 'history and scripts are kept'}

    def list(self):
        with self.engine._get_connection() as conn:
            names = [r[0] for r in conn.execute('SELECT DISTINCT name FROM rose_names ORDER BY name')]
        result = []
        for name in names:
            live = [v for v in self._versions(name) if not v['removed']]
            if live:
                v = live[-1]
                result.append({'name': name, 'version': v['version'], 'enabled': v['enabled'],
                               'pattern': v['pattern'], 'description': v['description']})
        return {'ok': True, 'reflexes': result}

    def history(self, name):
        versions = self._versions(name)
        if not versions:
            raise ReflexError(f'no reflex named {name}')
        with self.engine._get_connection() as conn:
            runs = conn.execute('''SELECT e.event_id, e.executed_at, e.exit_code, substr(e.output, 1, 200), n.version
                                   FROM reflex_executions e JOIN rose_names n ON n.rule_id = e.reflex_id
                                   WHERE n.name = ? ORDER BY e.executed_at DESC LIMIT 10''', (name,)).fetchall()
        return {'ok': True, 'name': name, 'versions': versions,
                'recent_runs': [dict(event=r[0][:16], at=time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(r[1])),
                                     exit_code=r[2], output=r[3], version=r[4]) for r in runs]}

    def test(self, name, example):
        """Would this line fire the live version? Runs the script with REFLEX_DRY_RUN=1."""
        live = [v for v in self._need(name) if not v['removed']][-1]
        if not isinstance(example, str) or not example.startswith('NOOBIA P'):
            raise ReflexError('example: a full sense line')
        matches = bool(re.search(live['pattern'], example)) and 'cause=reflex' not in example
        result = {'ok': True, 'name': name, 'version': live['version'], 'matches': matches}
        if matches:
            script = self.state / 'scripts' / f'{name}-v{live["version"]}.sh'
            done = run_script(script, 'test-' + str(int(time.time())), example, dry_run=True)
            result.update(dry_run_exit=done['exit_code'], dry_run_output=done['output'])
        return result


def run_script(script, event_id, line, dry_run=False, timeout=5.0):
    env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': str(Path.home()), 'LANG': 'C.UTF-8',
           'REFLEX_EVENT_ID': event_id, 'REFLEX_LINE': line, 'REFLEX_DRY_RUN': '1' if dry_run else '0',
           'NOOBIA_EVENT_ID': event_id, 'NOOBIA_EVENT': line[:2000], 'NOOBIA_CAUSE': 'reflex',
           'XDG_RUNTIME_DIR': os.environ.get('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')}
    try:
        with tempfile.TemporaryFile() as out:
            proc = subprocess.Popen(['/bin/sh', str(script), event_id, line], stdin=subprocess.DEVNULL,
                                    stdout=out, stderr=subprocess.STDOUT,
                                    env=env, cwd=str(Path(script).parent), start_new_session=True)
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
                return {'exit_code': 124, 'output': f'stopped after {timeout:g} s'}
            out.seek(0)
            text = out.read(4096).decode('utf-8', 'replace').strip()[:1000]
            return {'exit_code': proc.returncode, 'output': text}
    except OSError as exc:
        return {'exit_code': 126, 'output': str(exc)}


def handle(request, reflexes):
    action = request.get('action')
    name = request.get('name')
    fields = [request.get(k) for k in ('pattern', 'example', 'counter_example', 'script')]
    if action == 'create':
        return reflexes.create(name, *fields, request.get('description') or '')
    if action == 'modify':
        return reflexes.modify(name, *fields, request.get('description') or '')
    if action in ('enable', 'disable'):
        return reflexes.set_enabled(name, action == 'enable')
    if action == 'rollback':
        return reflexes.rollback(name)
    if action == 'remove':
        return reflexes.remove(name)
    if action == 'list':
        return reflexes.list()
    if action == 'history':
        return reflexes.history(name)
    if action == 'test':
        return reflexes.test(name, request.get('example'))
    raise ReflexError('action must be create, modify, test, enable, disable, rollback, remove, list or history')


def main():
    try:
        request = json.loads(sys.stdin.read() or '{}')
        if not isinstance(request, dict):
            raise ReflexError('input must be a JSON object')
        print(json.dumps(handle(request, Reflexes())))
        return 0
    except (ReflexError, OSError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}))
        return 1


if __name__ == '__main__':
    sys.exit(main())
