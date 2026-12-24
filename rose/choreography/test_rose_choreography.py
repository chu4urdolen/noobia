import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import rose_choreography as rc


class RoseChoreographyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.now = 2000.0
        self.old_env = {k: os.environ.get(k) for k in (
            'ROSE_CHOREOGRAPHY_STATE', 'ROSE_CHOREOGRAPHY_PARTICIPANTS',
            'ROSE_CHOREOGRAPHY_CUES', 'ROSE_CHOREOGRAPHY_LOG',
        )}
        os.environ['ROSE_CHOREOGRAPHY_STATE'] = str(self.root / 'choreography.json')
        os.environ['ROSE_CHOREOGRAPHY_PARTICIPANTS'] = str(self.root / 'participants.json')
        os.environ['ROSE_CHOREOGRAPHY_CUES'] = str(self.root / 'cues')
        os.environ['ROSE_CHOREOGRAPHY_LOG'] = str(self.root / 'rose-mode-log.jsonl')

    def tearDown(self):
        for k, v in self.old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def _write_participants(self, updated_at, participants):
        Path(os.environ['ROSE_CHOREOGRAPHY_PARTICIPANTS']).write_text(
            json.dumps({'updated_at': updated_at, 'participants': participants}),
            encoding='utf-8',
        )

    def test_on_off_and_auto_expiry(self):
        st = rc.handle({'action': 'status'}, clock=lambda: self.now)
        self.assertTrue(st['ok'])
        self.assertEqual(st['mode'], 'normal')
        self.assertIn('bridge_note', st)

        on = rc.handle({'action': 'on', 'duration_minutes': 20, 'note': 'first piece'}, clock=lambda: self.now)
        self.assertTrue(on['ok'])
        self.assertEqual(on['mode'], 'choreography')
        self.assertEqual(on['duration_s'], 1200)

        # Auto-expires after 20 minutes without an explicit off
        self.now += 1201.0
        expired = rc.handle({'action': 'status'}, clock=lambda: self.now)
        self.assertEqual(expired['mode'], 'normal')
        self.assertFalse(expired['active'])

        # Explicit on -> off
        rc.handle({'action': 'on', 'duration_minutes': 10}, clock=lambda: self.now)
        off = rc.handle({'action': 'off', 'note': 'thank you all'}, clock=lambda: self.now)
        self.assertTrue(off['ok'])
        self.assertEqual(off['mode'], 'normal')

    def test_duration_cap_and_cue_checks(self):
        with self.assertRaises(ValueError):
            rc.handle({'action': 'on', 'duration_minutes': 45}, clock=lambda: self.now)

        # Cue refused when mode is off
        res = rc.handle({'action': 'cue', 'target': 'iris', 'tool': 'iris_led'}, clock=lambda: self.now)
        self.assertFalse(res['ok'])

        rc.handle({'action': 'on', 'duration_minutes': 15}, clock=lambda: self.now)

        # Cue refused when participants snapshot is missing or stale
        res = rc.handle({'action': 'cue', 'target': 'iris', 'tool': 'iris_led'}, clock=lambda: self.now)
        self.assertFalse(res['ok'])

        self._write_participants(self.now - 300, {'iris': {'active': True, 'allowed_tools': ['iris_led']}})
        res = rc.handle({'action': 'cue', 'target': 'iris', 'tool': 'iris_led'}, clock=lambda: self.now)
        self.assertFalse(res['ok'])

        # Fresh snapshot: allowed tool queues; unallowed tool refused
        self._write_participants(self.now - 5, {'iris': {'active': True, 'allowed_tools': ['iris_led', 'iris_say']}})
        bad = rc.handle({'action': 'cue', 'target': 'iris', 'tool': 'iris_camera_capture'}, clock=lambda: self.now)
        self.assertFalse(bad['ok'])

        good = rc.handle(
            {'action': 'cue', 'target': 'iris', 'tool': 'iris_led', 'args': {'r': 0, 'g': 40, 'b': 120}},
            clock=lambda: self.now,
        )
        self.assertTrue(good['ok'])
        self.assertTrue(good['queued'])
        cues = list(Path(os.environ['ROSE_CHOREOGRAPHY_CUES']).glob('*.json'))
        self.assertEqual(len(cues), 1)

    def test_cli_exits_nonzero_on_refusal(self):
        proc = subprocess.run(
            [sys.executable, str(HERE / 'rose_choreography.py')],
            input=json.dumps({'action': 'cue', 'target': 'iris', 'tool': 'iris_led'}),
            text=True,
            capture_output=True,
            env=os.environ.copy(),
            timeout=10,
        )
        self.assertEqual(proc.returncode, 1)
        out = json.loads(proc.stdout)
        self.assertFalse(out['ok'])


if __name__ == '__main__':
    unittest.main()
