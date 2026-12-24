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
import lynx_sense_lend as lsl

SWITCH_TOOL = REPO / 'common/autonomy/tools/choreography_switch.py'


class LynxSenseLendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.now = 10000.0
        self.bt = 5000.0
        self.boot = 'boot-aaa'
        self.stop = self.root / 'autonomy.disable'
        self.loan_dir = self.root / 'loan'
        self.senses_dir = self.root / 'senses'
        self.loan = DeviceLoan(
            'Lynx',
            self.loan_dir,
            stop_files=(self.stop,),
            max_duration_s=1800,
            clock=lambda: self.now,
            boot_id_fn=lambda: self.boot,
            boottime_fn=lambda: self.bt,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _write_sense(self, rel, data, *, mtime=None):
        p = self.senses_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data), encoding='utf-8')
        if mtime is not None:
            os.utime(p, (mtime, mtime))

    def test_no_camera_code_path_exists(self):
        src = (HERE / 'lynx_sense_lend.py').read_text(encoding='utf-8').lower()
        self.assertNotIn('camera', src)
        self.assertEqual(
            set(lsl.ALLOWED_SENSES),
            {'light', 'sound_level', 'motion', 'proximity', 'compass', 'wifi_presence'},
        )

    def test_switch_and_lender_share_same_default_dir_without_env(self):
        env = {k: v for k, v in os.environ.items() if k != 'NOOBIA_CHOREOGRAPHY_DIR'}
        p_sw = subprocess.run(
            [sys.executable, str(SWITCH_TOOL)],
            input=json.dumps({'action': 'status'}),
            text=True, capture_output=True, env=env, timeout=10,
        )
        self.assertEqual(p_sw.returncode, 0, p_sw.stderr)
        sw_dir = json.loads(p_sw.stdout)['loan_dir']
        self.assertEqual(Path(sw_dir), choreography.DEFAULT_LOAN_DIR)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('NOOBIA_CHOREOGRAPHY_DIR', None)
            self.assertEqual(choreography.default_loan_dir(), Path(sw_dir))

    def test_real_phone_schemas_freshness_and_wifi_honesty(self):
        # Real Lynx phone shapes:
        # - motion: activity='resting', tilts=[[ts, deg], ...]
        # - magnet: cardinal='West', NO timestamp in file -> uses mtime
        # - wifi: only own link signal (no count) -> must NOT emit
        # - hearing: 23 days old -> stale -> must NOT emit
        self._write_sense('light/state.json', {'last_raw': 42, 'mode': 'bright', 'last_ts': 9995.0, 'note': 'SECRET'})
        self._write_sense('motion/state.json', {'activity': 'resting', 'tilts': [[9990.0, 3.5], [9997.0, 4.2]], 'last_ts': 9997.0})
        self._write_sense('proximity/state.json', {'last_dist': 1023, 'state': 'far', 'last_ts': 9998.0})
        self._write_sense('magnet/state.json', {'heading_deg': 270.0, 'cardinal': 'West'}, mtime=9996.0)
        self._write_sense('wifi/state.json', {
            'last_signal_dbm': -54, 't': 9999.0, 'ssid': 'OwnWifi', 'ipv4': '192.168.100.7',
        })
        self._write_sense('hearing/state.json', {
            'last_rms': 12.4, 'last_peak': 310, 'last_ts': 10000.0 - 23 * 86400,
            'transcript': 'private words must never leak',
        })

        readiness = lsl.sense_readiness(self.senses_dir, now=self.now)
        self.assertTrue(readiness['light'].startswith('fresh'))
        self.assertTrue(readiness['motion'].startswith('fresh'))
        self.assertTrue(readiness['compass'].startswith('fresh'))
        self.assertIn('asleep', readiness['sound_level'])
        self.assertIn('not wired yet', readiness['wifi_presence'])

        self.loan.grant(
            duration_s=900,
            allowed_senses=list(lsl.ALLOWED_SENSES),
            memory_mode='in_the_moment',
            chat_only=False,
        )
        cursor = self.loan_dir / 'cursor.json'
        lines = lsl.collect_lent_lines(self.loan, self.senses_dir, cursor_path=cursor)
        by_sense = {row['sense']: row for row in lines}
        self.assertEqual(set(by_sense.keys()), {'light', 'motion', 'proximity', 'compass'})
        self.assertIn('resting', by_sense['motion']['text'])
        self.assertIn('tilt 4.2 deg', by_sense['motion']['text'])
        self.assertIn('West', by_sense['compass']['text'])
        self.assertEqual(by_sense['compass']['at'], 9996.0)
        self.assertNotIn('SECRET', json.dumps(lines))
        self.assertNotIn('OwnWifi', json.dumps(lines))

        # Fresh hearing reading works without leaking words
        self._write_sense('hearing/state.json', {
            'last_rms': 12.4, 'last_peak': 310, 'quiet_rms': 6.0, 'last_ts': 9999.0,
            'transcript': 'never leak',
        })
        more = lsl.collect_lent_lines(self.loan, self.senses_dir, cursor_path=cursor)
        self.assertEqual(len(more), 1)
        self.assertEqual(more[0]['sense'], 'sound_level')
        self.assertNotIn('never leak', more[0]['text'])

    def test_clock_step_back_boottime_and_empty_boot_id(self):
        # Empty boot_id refused on grant
        bad_loan = DeviceLoan('Lynx', self.root / 'empty_boot', boot_id_fn=lambda: '')
        with self.assertRaises(RuntimeError):
            bad_loan.grant(duration_s=60, allowed_senses=['light'])

        # 600s loan: wall clock stepped back 500s must NOT extend timer
        self.loan.grant(duration_s=600, allowed_senses=['light'], memory_mode='in_the_moment')
        self.now -= 500.0
        self.bt += 300.0
        st = self.loan.status()
        self.assertTrue(st['active'])
        self.assertLessEqual(st['remaining_s'], 300.1)

        # Boottime reaches 601s -> expired even though wall clock is way behind
        self.bt += 301.0
        self.assertFalse(self.loan.status()['active'])
        self.assertEqual(self.loan.status()['reason'], 'expired')

        # Reboot ends loan
        self.now = 10000.0
        self.bt = 5000.0
        self.loan.grant(duration_s=600, allowed_senses=['light'])
        self.boot = 'boot-bbb'
        self.assertEqual(self.loan.status()['reason'], 'ended by reboot')

    def test_withdraw_wins_even_on_full_disk(self):
        self.loan.grant(duration_s=600, allowed_senses=['light'])
        self.assertTrue(self.loan.status()['active'])
        with mock.patch.object(choreography, '_atomic_write_json', side_effect=OSError(errno.ENOSPC, 'No space left')), \
                mock.patch.object(choreography, '_append_jsonl', side_effect=OSError(errno.ENOSPC, 'No space left')):
            out = self.loan.withdraw('disk full test')
        self.assertFalse(out['active'])
        self.assertFalse(self.loan.loan_path.exists())
        self.assertFalse(self.loan.status()['active'])

    def test_switch_tool_strict_boolean_remember_and_simulated_demo(self):
        env = os.environ.copy()
        env['NOOBIA_INHABITANT'] = 'Lynx'
        env['NOOBIA_CHOREOGRAPHY_DIR'] = str(self.root / 'sw')
        env['NOOBIA_STOP_FILES'] = str(self.stop)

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
        self.assertIn('Simulated demonstration', demo['note'])

        # Non-boolean remember MUST be refused (bool("false") trap)
        for bad_val in ('false', 'true', 1, 0, None):
            rc, bad = call({'action': 'on', 'duration_minutes': 5, 'senses': ['light'], 'remember': bad_val})
            self.assertEqual(rc, 1, f'should refuse remember={bad_val!r}')
            self.assertFalse(bad['ok'])

        rc, on = call({'action': 'on', 'duration_minutes': 5, 'senses': ['light'], 'remember': False})
        self.assertEqual(rc, 0, on)
        self.assertIs(on['remember'], False)
        rc, off = call({'action': 'off'})
        self.assertEqual(rc, 0, off)
        self.assertFalse(off['active'])


if __name__ == '__main__':
    unittest.main()
