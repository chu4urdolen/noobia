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

from choreography import DeviceLoan
from sense_filter import filter_event, scrub_line

SWITCH_TOOL = HERE.parents[1] / 'common/autonomy/tools/choreography_switch.py'


class SenseFilterAndSwitchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.now = 5000.0
        self.stop = self.root / 'autonomy.disable'
        self.lynx = DeviceLoan(
            'Lynx',
            self.root / 'lynx_loan',
            stop_files=(self.stop,),
            max_duration_s=1800,
            clock=lambda: self.now,
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_lynx_exact_terms_filter_and_privacy_scrub(self):
        # Nothing leaves before switch is ON
        self.assertIsNone(filter_event(self.lynx, 'light', 'lux=25'))

        self.lynx.grant(
            duration_s=900,
            allowed_senses=['light', 'sound', 'motion', 'proximity', 'compass', 'wifi'],
            memory_mode='in_the_moment',
            chat_only=False,
        )

        # Named senses pass with in_the_moment tag
        ev = filter_event(self.lynx, 'light', 'lux=42.1')
        self.assertIsNotNone(ev)
        self.assertEqual(ev['memory_mode'], 'in_the_moment')
        self.assertEqual(ev['summary'], 'lux=42.1')

        # Wi-Fi: neighbour SSIDs, MACs, IPs stripped; only counts & signal stay
        wifi = filter_event(
            self.lynx, 'wifi',
            'ssid="NeighbourWiFi" bssid=AA:BB:CC:DD:EE:FF ip=192.168.1.44 count=7 strongest=-54dBm',
        )
        self.assertIsNotNone(wifi)
        self.assertNotIn('NeighbourWiFi', wifi['summary'])
        self.assertNotIn('AA:BB', wifi['summary'])
        self.assertNotIn('192.168', wifi['summary'])
        self.assertIn('count=7', wifi['summary'])
        self.assertIn('strongest=-54dBm', wifi['summary'])

        # Wi-Fi line with only neighbour names and no numeric count/signal is dropped
        self.assertIsNone(filter_event(self.lynx, 'wifi', 'ssid="HomeNet" bssid=11:22:33:44:55:66'))

        # Sound / mic: level only, NEVER spoken words
        sound = filter_event(self.lynx, 'sound', 'level=28dB text="hello secret conversation"')
        self.assertIsNotNone(sound)
        self.assertEqual(sound['summary'], 'level=28dB')
        self.assertNotIn('secret', sound['summary'])

        # Pure speech without level reading is dropped completely
        self.assertIsNone(filter_event(self.lynx, 'sound', 'text="just words here"'))

        # Camera is not in allowed_senses -> dropped on device
        self.assertIsNone(filter_event(self.lynx, 'camera', 'person=1 /tmp/cam.jpg'))

        # Off-switch revokes immediately
        self.lynx.withdraw('done')
        self.assertIsNone(filter_event(self.lynx, 'light', 'lux=43.0'))

    def test_timer_expiry_and_local_stop_block_all_senses(self):
        self.lynx.grant(duration_s=300, allowed_senses=['motion', 'proximity', 'compass'])
        self.assertIsNotNone(filter_event(self.lynx, 'motion', 'accel=0.02'))
        self.stop.write_text('stop\n', encoding='utf-8')
        self.assertIsNone(filter_event(self.lynx, 'motion', 'accel=0.03'))
        self.stop.unlink()
        self.now += 301.0
        self.assertIsNone(filter_event(self.lynx, 'motion', 'accel=0.04'))

    def test_drop_in_choreography_switch_tool_cli_and_manifest(self):
        # Verify NOOBIA_TOOL manifest parses cleanly
        header = [line for line in SWITCH_TOOL.read_text(encoding='utf-8').splitlines() if line.startswith('# NOOBIA_TOOL:')]
        self.assertEqual(len(header), 1)
        meta = json.loads(header[0].split('# NOOBIA_TOOL:', 1)[1].strip())
        self.assertIn('test_switch', meta['parameters']['properties']['action']['enum'])

        env = os.environ.copy()
        env['NOOBIA_INHABITANT'] = 'Lynx'
        env['NOOBIA_CHOREOGRAPHY_DIR'] = str(self.root / 'tool_state')
        env['NOOBIA_STOP_FILES'] = str(self.stop)

        def call(payload):
            p = subprocess.run(
                [sys.executable, str(SWITCH_TOOL)],
                input=json.dumps(payload),
                text=True, capture_output=True, env=env, timeout=10,
            )
            return p.returncode, json.loads(p.stdout)

        # Dry-run test_switch works locally and leaves real switch OFF
        rc, out = call({'action': 'test_switch'})
        self.assertEqual(rc, 0, out)
        self.assertTrue(out['dry_run'])
        self.assertFalse(out['network_touched'])
        self.assertTrue(out['samples']['camera_blocked'])
        self.assertTrue(out['samples']['blocked_immediately_after_off'])
        self.assertNotIn('HomeNet', out['samples']['wifi_scrubbed'])
        self.assertNotIn('private', out['samples']['sound_level_only'])

        rc, st = call({'action': 'status'})
        self.assertEqual(rc, 0)
        self.assertFalse(st['active'])

        # Real on -> status -> off -> log
        rc, on = call({
            'action': 'on',
            'duration_minutes': 15,
            'senses': ['light', 'sound', 'motion', 'proximity', 'compass', 'wifi'],
            'memory_mode': 'in_the_moment',
        })
        self.assertEqual(rc, 0, on)
        self.assertTrue(on['active'])
        self.assertEqual(on['memory_mode'], 'in_the_moment')
        self.assertFalse(on['chat_only'])

        rc, off = call({'action': 'off', 'reason': 'testing off switch'})
        self.assertEqual(rc, 0, off)
        self.assertFalse(off['active'])

        rc, log = call({'action': 'log'})
        self.assertEqual(rc, 0, log)
        self.assertGreaterEqual(len(log['entries']), 2)

    def test_paths_omitted_in_other_senses(self):
        out = scrub_line('motion', 'file=/home/lynx/secret.raw tilt=12')
        self.assertNotIn('/home/lynx', out)
        self.assertIn('tilt=12', out)


if __name__ == '__main__':
    unittest.main()
