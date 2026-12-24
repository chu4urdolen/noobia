import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / 'common/orchestra'))
sys.path.insert(0, str(HERE))

from choreography import DeviceLoan
import lynx_sense_lend as lsl

SWITCH_TOOL = REPO / 'common/autonomy/tools/choreography_switch.py'


class LynxSenseLendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.now = 10000.0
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
        )

    def tearDown(self):
        self.tmp.cleanup()

    def _write_sense(self, rel, data):
        p = self.senses_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data), encoding='utf-8')

    def test_no_camera_code_path_exists(self):
        src = (HERE / 'lynx_sense_lend.py').read_text(encoding='utf-8').lower()
        self.assertNotIn('camera', src)
        self.assertEqual(
            set(lsl.ALLOWED_SENSES),
            {'light', 'sound_level', 'motion', 'proximity', 'compass', 'wifi_presence'},
        )

    def test_all_six_senses_built_purely_from_numbers_and_exact_wire_format(self):
        self._write_sense('light/state.json', {'last_raw': 42, 'mode': 'bright', 'last_ts': 9995.0, 'note': 'SECRET'})
        self._write_sense('hearing/state.json', {
            'last_rms': 12.4, 'last_peak': 310, 'quiet_rms': 6.0, 'last_ts': 9996.0,
            'transcript': 'private words must never leak', 'words': 'secret',
        })
        self._write_sense('motion/state.json', {'activity': 'still', 'tilts': [1.5, 2.3], 'last_ts': 9997.0})
        self._write_sense('proximity/state.json', {'last_dist': 1023, 'state': 'far', 'last_ts': 9998.0})
        self._write_sense('magnet/state.json', {'heading_deg': 180.2, 'cardinal': 'S', 'last_ts': 9999.0})
        self._write_sense('wifi/state.json', {
            'ap_count': 6, 'last_signal_dbm': -54, 't': 9999.5,
            'ssid': 'NeighbourHome5G', 'bssid': 'AA:BB:CC:DD:EE:FF', 'ipv4': '192.168.100.7',
        })

        # Off by default -> nothing leaves
        self.assertEqual(lsl.collect_lent_lines(self.loan, self.senses_dir), [])

        self.loan.grant(
            duration_s=900,
            allowed_senses=list(lsl.ALLOWED_SENSES),
            memory_mode='in_the_moment',
            chat_only=False,
        )
        cursor = self.loan_dir / 'cursor.json'
        lines = lsl.collect_lent_lines(self.loan, self.senses_dir, cursor_path=cursor)
        self.assertEqual(len(lines), 6)

        by_sense = {row['sense']: row for row in lines}
        for sense, row in by_sense.items():
            self.assertEqual(set(row.keys()), {'from', 'sense', 'text', 'at', 'expires_at', 'remember'})
            self.assertEqual(row['from'], 'Lynx')
            self.assertEqual(row['expires_at'], 10900.0)
            self.assertIs(row['remember'], False)

        # Verify zero private strings leaked from state.json
        blob = json.dumps(lines)
        for forbidden in ('SECRET', 'private words', 'NeighbourHome5G', 'AA:BB:CC', '192.168'):
            self.assertNotIn(forbidden, blob)

        self.assertIn('bright', by_sense['light']['text'])
        self.assertIn('rms 12.4', by_sense['sound_level']['text'])
        self.assertIn('still', by_sense['motion']['text'])
        self.assertIn('far', by_sense['proximity']['text'])
        self.assertIn('S', by_sense['compass']['text'])
        self.assertIn('6 networks nearby', by_sense['wifi_presence']['text'])
        self.assertIn('-54 dBm', by_sense['wifi_presence']['text'])

        # Second call with unchanged state emits nothing
        self.assertEqual(lsl.collect_lent_lines(self.loan, self.senses_dir, cursor_path=cursor), [])

    def test_reboot_ends_loan_and_local_stop_and_timer_win(self):
        self._write_sense('light/state.json', {'last_raw': 10, 'mode': 'bright', 'last_ts': 9999.0})
        self.loan.grant(duration_s=600, allowed_senses=['light'], memory_mode='in_the_moment')

        # Local stop wins immediately
        self.stop.write_text('stop\n', encoding='utf-8')
        self.assertEqual(lsl.collect_lent_lines(self.loan, self.senses_dir), [])
        self.stop.unlink()

        # Reboot ends loan permanently (never resumed)
        self.boot = 'boot-bbb'
        st = self.loan.status()
        self.assertFalse(st['active'])
        self.assertEqual(st['reason'], 'ended by reboot')
        self.assertEqual(lsl.collect_lent_lines(self.loan, self.senses_dir), [])

        # New loan on new boot expires cleanly on timer
        self.loan.grant(duration_s=60, allowed_senses=['light'], memory_mode='in_the_moment')
        self.now += 61.0
        self.assertEqual(self.loan.status()['reason'], 'expired')
        self.assertEqual(lsl.collect_lent_lines(self.loan, self.senses_dir), [])

    def test_switch_tool_dry_run_and_allowlist(self):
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

        rc, dry = call({'action': 'test_switch'})
        self.assertEqual(rc, 0, dry)
        self.assertTrue(dry['nothing_lent'])
        self.assertEqual(dry['after_reboot_reason'], 'ended by reboot')
        self.assertEqual(dry['after_timer_reason'], 'expired')
        self.assertFalse(dry['after_off_active'])

        # Rejects unknown sense names
        rc, bad = call({'action': 'on', 'duration_minutes': 10, 'senses': ['camera']})
        self.assertEqual(rc, 1)
        self.assertFalse(bad['ok'])

        # Accepts valid subset with remember=false default
        rc, on = call({'action': 'on', 'duration_minutes': 15, 'senses': ['light', 'wifi_presence']})
        self.assertEqual(rc, 0, on)
        self.assertFalse(on['remember'])
        rc, off = call({'action': 'off'})
        self.assertEqual(rc, 0, off)
        self.assertFalse(off['active'])


if __name__ == '__main__':
    unittest.main()
