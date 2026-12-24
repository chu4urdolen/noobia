"""Rose's reflexes: validation, versions, rollback, and firing without a model."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROSE = HERE.parent
sys.path[:0] = [str(HERE), str(ROSE / 'chatbot')]
os.environ.setdefault('NOOBIA_VIEWS_SINK', 'null')
import reflexd  # noqa: E402
from rose_reflex import ReflexError, Reflexes, handle  # noqa: E402

ATTACHED = 'NOOBIA P1 usb device.attached device=microphone'
DETACHED = 'NOOBIA P1 usb device.detached device=microphone'


def script(body):
    return '#!/bin/sh\n' + body + '\n'


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.d = Path(self.dir.name)
        self.r = Reflexes(self.d / 'state')
        self.marker = self.d / 'marker'

    def tearDown(self):
        self.dir.cleanup()

    def create(self, name='door-glow', body=None, pattern=r'usb device\.attached'):
        body = body or f'echo "$REFLEX_EVENT_ID v1" >> {self.marker}'
        return self.r.create(name, pattern, ATTACHED, DETACHED, script(body), 'a benign test reflex')


class ValidationTests(Base):
    def test_refusals(self):
        cases = [
            dict(name='Bad Name'),
            dict(pattern=r'usb device\.detached'),                          # misses the example
            dict(pattern=r'usb device'),                                     # matches the counter example
            dict(pattern=r'(a+)+'),
            dict(pattern=r'(x)\1'),
            dict(script='echo no shebang'),
            dict(script=script('sudo reboot')),
            dict(script=script('systemctl --user poweroff')),
            dict(script=script('systemctl poweroff')),
            dict(script=script('/noobia/rose_tools/calls/syra_plug.sh')),
            dict(script=script('rm -rf /')),
            dict(example='usb device.attached'),                             # not a full sense line
        ]
        for case in cases:
            args = dict(name='ok-name', pattern=r'usb device\.attached', example=ATTACHED,
                        counter_example=DETACHED, script=script('true'))
            args.update(case)
            with self.subTest(case=case), self.assertRaises(ReflexError):
                self.r.create(args['name'], args['pattern'], args['example'], args['counter_example'], args['script'])
        self.assertEqual(self.r.list()['reflexes'], [])

    def test_harmless_words_are_allowed(self):
        self.create(body='echo "shutdown_time is not a command here" > /dev/null')   # word boundary
        self.assertEqual(len(self.r.list()['reflexes']), 1)


class LifecycleTests(Base):
    def test_create_modify_rollback_remove(self):
        self.create()
        with self.assertRaises(ReflexError):
            self.create()                                                    # exists: use modify
        self.r.modify('door-glow', r'usb device\.attached', ATTACHED, DETACHED, script('echo v2'), 'v2')
        listing = self.r.list()['reflexes']
        self.assertEqual((listing[0]['version'], listing[0]['enabled']), (2, True))
        history = self.r.history('door-glow')['versions']
        self.assertEqual([(v['version'], v['enabled']) for v in history], [(1, False), (2, True)])
        self.assertEqual(self.r.rollback('door-glow')['version'], 1)
        self.assertEqual(self.r.list()['reflexes'][0]['version'], 1)
        with self.assertRaises(ReflexError):
            self.r.rollback('door-glow')                                     # nothing older than v1
        self.r.set_enabled('door-glow', False)
        self.assertFalse(self.r.list()['reflexes'][0]['enabled'])
        self.r.remove('door-glow')
        self.assertEqual(self.r.list()['reflexes'], [])
        self.assertEqual(len(self.r.history('door-glow')['versions']), 2)  # history kept
        self.create(body='true')                                           # the name can be reused
        self.assertEqual(self.r.list()['reflexes'][0]['version'], 3)

    def test_script_versions_are_immutable_files(self):
        self.create()
        path = self.r.state / 'scripts' / 'door-glow-v1.sh'
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o700)
        with self.assertRaises(FileExistsError):
            self.r._write_script('door-glow', 1, script('echo changed'))

    def test_dry_run(self):
        self.create(body='echo "dry=$REFLEX_DRY_RUN line=$REFLEX_LINE"')
        result = self.r.test('door-glow', ATTACHED)
        self.assertTrue(result['matches'])
        self.assertEqual(result['dry_run_output'], f'dry=1 line={ATTACHED}')
        self.assertFalse(self.r.test('door-glow', DETACHED)['matches'])

    def test_tool_json_interface(self):
        out = handle({'action': 'create', 'name': 'door-glow', 'pattern': r'usb device\.attached',
                      'example': ATTACHED, 'counter_example': DETACHED, 'script': script('true'),
                      'description': None}, self.r)
        self.assertTrue(out['ok'])
        self.assertEqual(handle({'action': 'list'}, self.r)['reflexes'][0]['name'], 'door-glow')


class FakeJournal:
    def __init__(self, entries):
        self.batches, self.cursor, self.saved = [entries], None, []

    def read(self):
        return self.batches.pop(0) if self.batches else []

    def advance(self, cursor):
        self.cursor = cursor

    def save(self):
        self.saved.append(self.cursor)


class RunnerTests(Base):
    def runner(self, entries, stops=(), **kw):
        self.emitted = []
        journal = FakeJournal(entries)
        r = reflexd.Runner(self.r, journal, emit=lambda p, s, e, fields=None, text='': self.emitted.append(
            (p, s, e, fields, text)), stops=list(stops), **kw)
        return r, journal

    def test_fires_once_per_event_without_any_model(self):
        """Backlog R08 acceptance: create, fire deterministically, modify, remove."""
        self.create()
        runner, journal = self.runner([('c1', ATTACHED), ('c2', DETACHED), ('c3', ATTACHED)], cooldown_s=0)
        fired = runner.step()
        self.assertEqual([f['exit_code'] for f in fired], [0, 0])
        self.assertEqual(len(self.marker.read_text().splitlines()), 2)
        self.assertEqual(journal.saved, ['c3'])
        self.assertEqual([e[:3] for e in self.emitted], [(0, 'reflex', 'fired')] * 2)
        self.assertEqual(self.emitted[0][3]['cause'], 'reflex')
        # Re-reading the same journal entries (crash before save) runs nothing again.
        journal.batches.append([('c1', ATTACHED), ('c3', ATTACHED)])
        self.assertEqual(runner.step(), [])
        # Modify: the new version fires on the next event.
        self.r.modify('door-glow', r'usb device\.attached', ATTACHED, DETACHED,
                      script(f'echo v2 >> {self.marker}'), 'v2')
        journal.batches.append([('c4', ATTACHED)])
        runner.step()
        self.assertEqual(self.marker.read_text().splitlines()[-1], 'v2')
        # Remove: nothing fires any more.
        self.r.remove('door-glow')
        journal.batches.append([('c5', ATTACHED)])
        self.assertEqual(runner.step(), [])

    def test_no_self_trigger_loop(self):
        self.create(pattern=r'reflex|usb device\.attached')
        runner, _ = self.runner([('c1', 'NOOBIA P0 reflex fired name=door-glow version=1 exit=0 cause=reflex')])
        self.assertEqual(runner.step(), [])

    def test_failure_reaches_rose_as_p1(self):
        self.create(body='echo broken >&2; exit 3')
        runner, _ = self.runner([('c1', ATTACHED)])
        runner.step()
        self.assertEqual(self.emitted[0][:3], (1, 'reflex', 'failed'))
        self.assertEqual(self.emitted[0][3]['exit'], 3)
        self.assertIn('broken', self.emitted[0][4])

    def test_rate_limit(self):
        self.create()
        runner, _ = self.runner([(f'c{i}', ATTACHED) for i in range(10)], cooldown_s=0)
        fired = runner.step()
        self.assertEqual(len(fired), reflexd.RATE)
        self.assertEqual([e[2] for e in self.emitted].count('rate_limited'), 1)

    def test_cooldown_holds_back_rapid_repeats(self):
        self.create()
        now = [1000.0]
        runner, journal = self.runner([('c1', ATTACHED), ('c2', ATTACHED)], clock=lambda: now[0])
        self.assertEqual(len(runner.step()), 1)
        now[0] += reflexd.COOLDOWN_S + 0.1
        journal.batches.append([('c3', ATTACHED)])
        self.assertEqual(len(runner.step()), 1)

    def test_bad_regex_does_not_stop_other_rules(self):
        self.create()
        with self.r.engine._get_connection() as conn:
            cur = conn.execute(
                "INSERT INTO reflexes (pattern, script_path, enabled, author, version, description, created_at, updated_at) "
                "VALUES ('([', '/bin/true', 1, 'rose', 1, 'bad', 0, 0)")
            conn.execute("INSERT INTO rose_names (name, version, rule_id, created_at) VALUES ('bad-re', 1, ?, 0)", (cur.lastrowid,))
        runner, _ = self.runner([('c1', ATTACHED)])
        fired = runner.step()
        self.assertEqual([f['name'] for f in fired], ['door-glow'])

    def test_run_script_sets_noobia_cause_closes_stdin_and_tags_echo(self):
        autonomy = Path(os.environ.get('NOOBIA', '/noobia')) / 'common/autonomy'
        quiet_line = 'NOOBIA P1 quiet time minutes=90'
        self.r.create('quiet-note', r'quiet time', quiet_line, DETACHED,
                      script(f'cat; echo "cause=$NOOBIA_CAUSE id=$NOOBIA_EVENT_ID"; '
                             f'NOOBIA_VIEWS_SINK=null python3 -c "import sys; sys.path.insert(0, {str(autonomy)!r}); '
                             'import sense; print(sense.emit(1, \'quiet\', \'time\', fields={\'minutes\': 90}))"'),
                      'Rose quiet-time reflex test')
        runner, _ = self.runner([('c1', quiet_line)])
        fired = runner.step()
        self.assertEqual(fired[0]['exit_code'], 0)
        self.assertIn('cause=reflex', fired[0]['output'])
        self.assertIn(f"id={fired[0]['event']}", fired[0]['output'])
        emitted_line = fired[0]['output'].splitlines()[-1]
        self.assertIn('cause=reflex', emitted_line)
        # Re-feeding that emitted line to reflexd must not re-trigger the reflex
        runner2, _ = self.runner([('c2', emitted_line)], cooldown_s=0)
        self.assertEqual(runner2.step(), [])

    def test_setsid_child_cannot_hang_run_script(self):
        import time as _time
        import rose_reflex
        s = self.d / 'setsid-test.sh'
        s.write_text('#!/bin/sh\nsetsid sleep 9 & echo started\n')
        s.chmod(0o700)
        began = _time.monotonic()
        done = rose_reflex.run_script(s, 'e-setsid', 'NOOBIA P1 quiet time minutes=90', timeout=1.0)
        elapsed = _time.monotonic() - began
        self.assertLess(elapsed, 2.5)
        self.assertEqual(done['exit_code'], 0)
        self.assertIn('started', done['output'])

    def test_stop_file_drops_lines_without_replay(self):
        self.create()
        stop = self.d / 'reflex.disable'
        stop.touch()
        runner, journal = self.runner([('c1', ATTACHED)], stops=[stop])
        self.assertEqual(runner.step(), [])
        self.assertEqual(journal.saved, ['c1'])
        stop.unlink()
        self.assertEqual(runner.step(), [])                                  # c1 is not replayed
        self.assertFalse(self.marker.exists())

    def test_script_timeout(self):
        import functools
        import rose_reflex
        self.create(body='sleep 30')
        runner, _ = self.runner([('c1', ATTACHED)])
        with mock.patch.object(reflexd, 'run_script', functools.partial(rose_reflex.run_script, timeout=0.5)):
            fired = runner.step()
        self.assertEqual(fired[0]['exit_code'], 124)
        self.assertEqual(self.emitted[0][:3], (1, 'reflex', 'failed'))


class JournalTests(unittest.TestCase):
    def test_reanchors_after_three_failures(self):
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            import subprocess
            if '--after-cursor' in cmd:
                return subprocess.CompletedProcess(cmd, 1, '', 'Failed to seek to cursor')
            line = json.dumps({'__CURSOR': 'tail', 'MESSAGE': 'x'})
            return subprocess.CompletedProcess(cmd, 0, line + '\n', '')
        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / 'c.json'
            state.write_text(json.dumps({'cursor': 'bad'}))
            j = reflexd.Journal(state, run=run)
            with mock.patch.object(sys, 'stderr'):
                for _ in range(3):
                    j.read()
            self.assertEqual(j.cursor, 'tail')
            self.assertEqual(json.loads(state.read_text())['cursor'], 'tail')


class RegistryTests(unittest.TestCase):
    def test_discovered_by_the_chatbot(self):
        from core import Tools
        names = [d['name'] for d in Tools(ROSE / 'calls').definitions()]
        self.assertIn('rose_reflex', names)


if __name__ == '__main__':
    unittest.main()
