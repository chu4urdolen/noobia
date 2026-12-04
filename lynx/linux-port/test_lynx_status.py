#!/usr/bin/env python3
"""Unit tests for the guards section of lynx-status.py (G5b, 2026-12-04).

Pure repo-side tests: every device path is swapped for a temp file, so no
Lynx hardware, /sys, /proc, or service state is touched."""

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location(
    'lynx_status', HERE / 'lynx-status.py')
lynx_status = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(lynx_status)


class ParseShellConfTest(unittest.TestCase):
    def test_none_text(self):
        self.assertEqual(lynx_status.parse_shell_conf(None), {})

    def test_plain_assignments(self):
        text = 'BATTERY_STOP_MILLIDEG=60000\nTHERMAL_STOP_MILLIDEG=65000\n'
        conf = lynx_status.parse_shell_conf(text)
        self.assertEqual(conf['BATTERY_STOP_MILLIDEG'], '60000')
        self.assertEqual(conf['THERMAL_STOP_MILLIDEG'], '65000')

    def test_comments_blank_and_export(self):
        text = (
            '# Lynx guards, shell-sourced\n'
            '\n'
            'export THERMAL_STOP_MILLIDEG=65000\n'
            'BATTERY_STOP_MILLIDEG=60000  # Tom 2026-12-04: 60 C\n'
            '   \n'
        )
        conf = lynx_status.parse_shell_conf(text)
        self.assertEqual(conf['BATTERY_STOP_MILLIDEG'], '60000')
        self.assertEqual(conf['THERMAL_STOP_MILLIDEG'], '65000')
        self.assertEqual(len(conf), 2)

    def test_quoted_value(self):
        conf = lynx_status.parse_shell_conf('BATTERY_STOP_MILLIDEG="60000"\n')
        self.assertEqual(conf['BATTERY_STOP_MILLIDEG'], '60000')

    def test_junk_lines_skipped_not_fatal(self):
        conf = lynx_status.parse_shell_conf('no equals sign here\nKEY=\n')
        self.assertEqual(conf.get('KEY'), '')


class GuardsSectionTest(unittest.TestCase):
    NEW_SCRIPT = 'BATTERY_STOP_MILLIDEG=${BATTERY_STOP_MILLIDEG:-60000}\n'
    OLD_SCRIPT = 'hard-coded 65000, no conf\n'

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        self.guards_conf = tmp / 'guards.conf'
        self.guard_switch = tmp / 'power-thermal-guard.disable'
        self.pidfile = tmp / 'health-supervisor.pid'
        self.script_new = tmp / 'new-lynx-health-supervisor.sh'
        self.script_old = tmp / 'old-lynx-health-supervisor.sh'
        self.cmdline = tmp / 'cmdline'
        self.script_new.write_text(self.NEW_SCRIPT)
        self.script_old.write_text(self.OLD_SCRIPT)
        self._patches = [
            mock.patch.object(lynx_status, 'GUARDS_CONF', self.guards_conf),
            mock.patch.object(lynx_status, 'GUARD_SWITCH', self.guard_switch),
            mock.patch.object(lynx_status, 'HEALTH_PIDFILE', self.pidfile),
        ]
        for patch in self._patches:
            patch.start()

    def tearDown(self):
        for patch in reversed(self._patches):
            patch.stop()
        self._tmp.cleanup()

    def _fake_read(self, path):
        path = str(path)
        if path == str(self.guards_conf):
            return self.guards_conf.read_text().strip() if self.guards_conf.exists() else None
        if path == str(self.pidfile):
            return self.pidfile.read_text().strip() if self.pidfile.exists() else None
        if path == '/proc/4242/cmdline' and self.cmdline.exists():
            return self.cmdline.read_text().replace('\x00', ' ').strip()
        return None

    def _fake_read_bytes(self, path):
        path = Path(str(path))
        return path.read_bytes() if path.exists() else None

    def _section_with(self, script, conf_text=None):
        if conf_text is not None:
            self.guards_conf.write_text(conf_text)
        self.pidfile.write_text('4242\n')
        self.cmdline.write_text('sh\x00%s\x00--watch\x00' % script)
        with mock.patch.object(lynx_status, 'read', self._fake_read), \
             mock.patch.object(lynx_status, 'read_bytes', self._fake_read_bytes):
            return lynx_status.guards_section()

    def test_new_supervisor_configured_is_clean(self):
        section = self._section_with(
            str(self.script_new),
            'BATTERY_STOP_MILLIDEG=60000\nTHERMAL_STOP_MILLIDEG=65000\n')
        self.assertEqual(section['battery_stop_millideg'], 60000)
        self.assertEqual(section['thermal_stop_millideg'], 65000)
        self.assertFalse(section['guard_disable_flag'])
        supervisor = section['supervisor']
        self.assertEqual(supervisor['pid'], 4242)
        self.assertEqual(supervisor['script_path'], str(self.script_new))
        expected = hashlib.sha256(self.NEW_SCRIPT.encode()).hexdigest()
        self.assertEqual(supervisor['sha256'], expected)
        self.assertTrue(supervisor['reads_guards_conf'])
        self.assertEqual(lynx_status.guards_issues(section), [])
        json.dumps(section)  # must serialize for the JSON snapshot

    def test_old_supervisor_is_stale(self):
        section = self._section_with(
            str(self.script_old), 'BATTERY_STOP_MILLIDEG=60000\n')
        supervisor = section['supervisor']
        self.assertFalse(supervisor['reads_guards_conf'])
        self.assertIn('health_supervisor_stale',
                      lynx_status.guards_issues(section))

    def test_missing_pidfile_is_not_running(self):
        self.cmdline.write_text('sh\x00/x\x00--watch\x00')
        with mock.patch.object(lynx_status, 'read', self._fake_read), \
             mock.patch.object(lynx_status, 'read_bytes', self._fake_read_bytes):
            section = lynx_status.guards_section()
        self.assertIsNone(section['supervisor']['pid'])
        issues = lynx_status.guards_issues(section)
        self.assertIn('health_supervisor_not_running', issues)

    def test_unconfigured_key_is_named(self):
        section = self._section_with(str(self.script_new))  # no guards.conf
        self.assertIsNone(section['battery_stop_millideg'])
        self.assertIn('battery_stop_millideg_unconfigured',
                      lynx_status.guards_issues(section))

    def test_disable_flag_reported_not_assumed(self):
        self.guard_switch.touch()
        section = self._section_with(
            str(self.script_new), 'BATTERY_STOP_MILLIDEG=60000\n')
        self.assertTrue(section['guard_disable_flag'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
