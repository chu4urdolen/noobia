import errno
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / 'common/orchestra'))
sys.path.insert(0, str(HERE))

import choreography
from choreography import DeviceLoan
import iris_sense_lend as isl

SWITCH_TOOL = HERE / 'iris_choreography_switch.py'


class IrisChoreographyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.now = 20000.0
        self.bt = 8000.0
        self.boot = 'neo-boot-1'
        self.stop = self.root / 'disable'
        self.loan_dir = self.root / 'loan'
        self.senses_dir = self.root / 'sense-state'
        self.loan = DeviceLoan(
            'Iris',
            self.loan_dir,
            stop_files=(self.stop,),
            max_duration_s=1800,
            clock=lambda: self.now,
            boot_id_fn=lambda: self.boot,
            boottime_fn=lambda: self.bt,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _write_sense(self, name, data, *, mtime):
        p = self.senses_dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data), encoding='utf-8')
        os.utime(p, (mtime, mtime))

    def test_real_neo_schemas_all_four_senses_live_only(self):
        self._write_sense('iris_env.json', {
            'light_band': 'bright',
            'light_raw': 3514.0,
            'distance_band': 'near',
            'temp_c': 22.0,
            'humidity': 49.5,
            'distance_window': [4.5, 4.5, 4.6],
            'secret': 'NEVER_LEAK',
        }, mtime=19995.0)
        self._write_sense('iris_sound.json', {
            'sound_band': 'quiet',
            'rms': 16.0,
            'words': 'NEVER_LEAK',
        }, mtime=19996.0)

        # Off -> nothing lent
        self.assertEqual(isl.collect_lent_lines(self.loan, self.senses_dir), [])

        self.loan.grant(duration_s=600, allowed_senses=list(isl.ALLOWED_SENSES), memory_mode='in_the_moment')
        cursor = self.loan_dir / 'cursor.json'
        lines = isl.collect_lent_lines(self.loan, self.senses_dir, cursor_path=cursor)
        self.assertEqual(len(lines), 4)
        by_sense = {row['sense']: row for row in lines}
        self.assertEqual(set(by_sense.keys()), {'light', 'distance', 'sound_level', 'climate'})
        for row in lines:
            self.assertEqual(row['from'], 'Iris')
            self.assertIs(row['remember'], False)
            self.assertNotIn('NEVER_LEAK', row['text'])
        self.assertIn('bright', by_sense['light']['text'])
        self.assertIn('4.6 cm', by_sense['distance']['text'])
        self.assertIn('22.0 C', by_sense['climate']['text'])
        self.assertIn('quiet', by_sense['sound_level']['text'])

        # Unchanged state emits nothing
        self.assertEqual(isl.collect_lent_lines(self.loan, self.senses_dir, cursor_path=cursor), [])

    def test_stale_readings_not_lent_and_reported_asleep(self):
        self._write_sense('iris_env.json', {'light_band': 'bright', 'light_raw': 1000.0}, mtime=19000.0)
        self.loan.grant(duration_s=600, allowed_senses=['light'], memory_mode='in_the_moment')
        self.assertEqual(isl.collect_lent_lines(self.loan, self.senses_dir), [])
        readiness = isl.sense_readiness(self.senses_dir, now=self.now)
        self.assertIn('asleep', readiness['light'])

    def test_three_states_and_shared_default_dir_without_env(self):
        # Verify NOOBIA_TOOL manifest parses cleanly
        header = [line for line in SWITCH_TOOL.read_text(encoding='utf-8').splitlines() if line.startswith('# NOOBIA_TOOL:')]
        self.assertEqual(len(header), 1)
        meta = json.loads(header[0].split('# NOOBIA_TOOL:', 1)[1].strip())
        self.assertEqual(meta['parameters']['properties']['state']['enum'], ['live_only', 'my_own_memory', 'off'])

        # Without env, switch and lender share DEFAULT_IRIS_LOAN_DIR
        clean_env = {k: v for k, v in os.environ.items() if k not in ('IRIS_CHOREOGRAPHY_DIR', 'IRIS_SENSE_STATE_DIR')}
        p_def = subprocess.run(
            [sys.executable, str(SWITCH_TOOL)],
            input=json.dumps({'action': 'status'}),
            text=True, capture_output=True, env=clean_env, timeout=10,
        )
        self.assertEqual(p_def.returncode, 0, p_def.stderr)
        self.assertEqual(Path(json.loads(p_def.stdout)['loan_dir']), isl.DEFAULT_IRIS_LOAN_DIR)

        env = os.environ.copy()
        env['IRIS_CHOREOGRAPHY_DIR'] = str(self.root / 'sw')
        env['IRIS_SENSE_STATE_DIR'] = str(self.senses_dir)
        env['IRIS_STOP_FILES'] = str(self.stop)

        def call(payload):
            p = subprocess.run(
                [sys.executable, str(SWITCH_TOOL)],
                input=json.dumps(payload),
                text=True, capture_output=True, env=env, timeout=10,
            )
            return p.returncode, json.loads(p.stdout)

        rc, demo = call({'action': 'test_switch'})
        self.assertEqual(rc, 0, demo)
        self.assertTrue(demo['simulated'])
        self.assertEqual(demo['during_live_only'], 'live_only')
        self.assertEqual(demo['after_off'], 'off')
        self.assertEqual(demo['after_reboot_reason'], 'ended by reboot')

        # Default when turning on is live_only, rose_may_record=False, own_photo_allowed=False
        rc, live = call({'action': 'set', 'duration_minutes': 10})
        self.assertEqual(rc, 0, live)
        self.assertEqual(live['state'], 'live_only')
        self.assertFalse(live['rose_may_record'])
        self.assertFalse(live['own_photo_allowed'])

        # Middle state: my_own_memory -> own_photo_allowed=True, rose_may_record STILL False
        rc, mid = call({'action': 'set', 'state': 'my_own_memory', 'duration_minutes': 15})
        self.assertEqual(rc, 0, mid)
        self.assertEqual(mid['state'], 'my_own_memory')
        self.assertFalse(mid['rose_may_record'])
        self.assertTrue(mid['own_photo_allowed'])

        # Immediate off
        rc, off = call({'action': 'off'})
        self.assertEqual(rc, 0, off)
        self.assertEqual(off['state'], 'off')
        self.assertFalse(off['active'])

    def test_local_stop_reboot_and_full_disk_off(self):
        self.loan.grant(duration_s=600, allowed_senses=['light'])
        self.stop.write_text('stop\n', encoding='utf-8')
        self.assertFalse(self.loan.status()['active'])
        self.stop.unlink()

        self.boot = 'neo-boot-2'
        self.assertEqual(self.loan.status()['reason'], 'ended by reboot')

        self.loan.grant(duration_s=600, allowed_senses=['light'])
        with mock.patch.object(choreography, '_atomic_write_json', side_effect=OSError(errno.ENOSPC, 'full')), \
                mock.patch.object(choreography, '_append_jsonl', side_effect=OSError(errno.ENOSPC, 'full')):
            self.loan.withdraw('disk full')
        self.assertFalse(self.loan.status()['active'])


if __name__ == '__main__':
    unittest.main()
