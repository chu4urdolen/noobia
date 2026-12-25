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
sys.path.insert(0, str(REPO / 'iris/senses'))
sys.path.insert(0, str(HERE))

import choreography
from choreography import DeviceLoan
import iris_sense_lend as isl
import readers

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

    def _write_sense(self, name, data):
        p = self.senses_dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data), encoding='utf-8')

    def test_band_vocabularies_match_readers_py(self):
        self.assertEqual(isl._LIGHT_BANDS, {name for name, _ in readers.LIGHT_LEVELS})
        self.assertEqual(isl._DIST_BANDS, {name for name, _ in readers.DISTANCE_LEVELS})
        self.assertEqual(isl._SOUND_BANDS, {name for name, _ in readers.SOUND_LEVELS})

    def test_readers_stamp_real_reads_and_preserve_climate_baselines(self):
        env_sense = readers.IrisEnvironmentSense(client=mock.Mock())
        # Initial read
        _, st1 = env_sense.detect({}, {'light': 1500.0, 'distance_cm': 20.0, 'temp_c': 21.0, 'humidity': 50.0}, 1000.0)
        self.assertEqual(st1['light_at'], 1000.0)
        self.assertEqual(st1['light_band'], 'indoor')
        self.assertEqual(st1['distance_at'], 1000.0)
        self.assertEqual(st1['temp_current_c'], 21.0)
        self.assertEqual(st1['temp_at'], 1000.0)
        self.assertEqual(st1['humidity_current'], 50.0)
        self.assertEqual(st1['humidity_at'], 1000.0)

        # Small climate drift (< 1.5 C, < 8%): baseline stays, current + timestamp update!
        events, st2 = env_sense.detect(st1, {'temp_c': 21.8, 'humidity': 53.0}, 1015.0)
        self.assertEqual(events, [])
        self.assertEqual(st2['temp_c'], 21.0)
        self.assertEqual(st2['temp_current_c'], 21.8)
        self.assertEqual(st2['temp_at'], 1015.0)
        self.assertEqual(st2['humidity'], 50.0)
        self.assertEqual(st2['humidity_current'], 53.0)
        self.assertEqual(st2['humidity_at'], 1015.0)

        # Failed read (empty obs): timestamps must NOT advance!
        _, st3 = env_sense.detect(st2, {}, 1200.0)
        self.assertEqual(st3['light_at'], 1000.0)
        self.assertEqual(st3['distance_at'], 1000.0)
        self.assertEqual(st3['temp_at'], 1015.0)

        # Sound reader stamps rms_at only when ok
        snd = readers.IrisSoundSense(client=mock.Mock())
        _, s1 = snd.detect({}, {'ok': True, 'rms': 300.0}, 1000.0)
        self.assertEqual(s1['sound_band'], 'ambient')
        self.assertEqual(s1['rms_at'], 1000.0)
        _, s2 = snd.detect(s1, {'ok': False}, 1200.0)
        self.assertEqual(s2['rms_at'], 1000.0)

    def test_lender_uses_per_reading_timestamps_and_deduplicates_on_text(self):
        # File just written (0s mtime) but failed reads (old *_at) -> NOT lent!
        self._write_sense('iris_env.json', {
            'light_band': 'indoor', 'light_raw': 1500.0, 'light_at': 19000.0,
            'distance_band': 'near', 'distance_window': [6.0], 'distance_at': 19000.0,
            'temp_c': 18.0, 'temp_current_c': 21.8, 'temp_at': 19995.0,
            'humidity': 40.0, 'humidity_current': 53.0, 'humidity_at': 19995.0,
        })
        self._write_sense('iris_sound.json', {
            'sound_band': 'ambient', 'rms': 300.0, 'rms_at': 19996.0,
        })

        readiness = isl.sense_readiness(self.senses_dir, now=self.now)
        self.assertIn('asleep', readiness['light'])
        self.assertIn('asleep', readiness['distance'])
        self.assertTrue(readiness['climate'].startswith('fresh'))
        self.assertTrue(readiness['sound_level'].startswith('fresh'))

        self.loan.grant(duration_s=600, allowed_senses=list(isl.ALLOWED_SENSES), memory_mode='in_the_moment')
        cursor = self.loan_dir / 'cursor.json'
        lines = isl.collect_lent_lines(self.loan, self.senses_dir, cursor_path=cursor)
        by_sense = {row['sense']: row for row in lines}
        self.assertEqual(set(by_sense.keys()), {'climate', 'sound_level'})
        self.assertIn('21.8 C', by_sense['climate']['text'])
        self.assertIn('53.0% humidity', by_sense['climate']['text'])
        self.assertIn('ambient', by_sense['sound_level']['text'])
        self.assertIs(by_sense['climate']['remember'], False)

        # Same value with newer timestamp must NOT re-emit (text-only dedup)
        self._write_sense('iris_sound.json', {'sound_band': 'ambient', 'rms': 300.0, 'rms_at': 19999.0})
        self.assertEqual(isl.collect_lent_lines(self.loan, self.senses_dir, cursor_path=cursor), [])

        # Changed value DOES emit
        self._write_sense('iris_sound.json', {'sound_band': 'active', 'rms': 900.0, 'rms_at': 20000.0})
        more = isl.collect_lent_lines(self.loan, self.senses_dir, cursor_path=cursor)
        self.assertEqual(len(more), 1)
        self.assertIn('active', more[0]['text'])

    def test_middle_state_survives_separate_status_process_and_senses_required(self):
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

        # Omitting senses is refused (never silently lends all four)
        rc, bad = call({'action': 'set', 'state': 'live_only', 'duration_minutes': 10})
        self.assertEqual(rc, 1)
        self.assertFalse(bad['ok'])

        # Set my_own_memory in process 1 -> check status in SEPARATE process 2
        rc, mid = call({'action': 'set', 'state': 'my_own_memory', 'duration_minutes': 15, 'senses': ['light', 'sound_level']})
        self.assertEqual(rc, 0, mid)
        self.assertEqual(mid['state'], 'my_own_memory')
        self.assertTrue(mid['own_photo_allowed'])
        self.assertFalse(mid['rose_may_record'])

        rc, st = call({'action': 'status'})
        self.assertEqual(rc, 0, st)
        self.assertEqual(st['state'], 'my_own_memory')
        self.assertTrue(st['own_photo_allowed'])
        self.assertFalse(st['rose_may_record'])
        self.assertEqual(st['allowed_senses'], ['light', 'sound_level'])

        # Audit log records mode_state explicitly (Iris's request)
        rc, log_out = call({'action': 'log'})
        self.assertEqual(rc, 0, log_out)
        granted = [e for e in log_out['entries'] if e.get('event') == 'loan_granted']
        self.assertEqual(granted[-1].get('mode_state'), 'my_own_memory')

        # Off in process 3 -> status in process 4
        rc, off = call({'action': 'off'})
        self.assertEqual(rc, 0, off)
        rc, st2 = call({'action': 'status'})
        self.assertEqual(st2['state'], 'off')
        self.assertFalse(st2['own_photo_allowed'])

    def test_local_stop_reboot_and_full_disk_off(self):
        self.loan.grant(duration_s=600, allowed_senses=['light'], mode_state='my_own_memory')
        self.stop.write_text('stop\n', encoding='utf-8')
        self.assertFalse(self.loan.status()['active'])
        self.stop.unlink()

        self.boot = 'neo-boot-2'
        self.assertEqual(self.loan.status()['reason'], 'ended by reboot')

        self.loan.grant(duration_s=600, allowed_senses=['light'], mode_state='live_only')
        with mock.patch.object(choreography, '_atomic_write_json', side_effect=OSError(errno.ENOSPC, 'full')), \
                mock.patch.object(choreography, '_append_jsonl', side_effect=OSError(errno.ENOSPC, 'full')):
            self.loan.withdraw('disk full')
        self.assertFalse(self.loan.status()['active'])


if __name__ == '__main__':
    unittest.main()
