#!/usr/bin/env python3
"""Offline tests for NA-71: the boot initd and the Nexus confirmer (no phone contact)."""

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import lynx_hardening_confirm as conf  # noqa: E402

INITD = HERE / "lynx-hardening.initd"


class InitdTest(unittest.TestCase):
    def run_start(self, disable=(), fail=()):
        tmp = Path(tempfile.mkdtemp())
        log = tmp / "calls"
        for name in ("lynx-sysctl-trial", "lynx-firewall-legacy"):
            f = tmp / name
            code = 1 if name in fail else 0
            f.write_text(f'#!/bin/sh\necho "{name} $1 delay=$LYNX_SYSCTL_DELAY$LYNX_FIREWALL_DELAY" >> "{log}"\nexit {code}\n')
            f.chmod(0o755)
        etc = tmp / "etc"
        etc.mkdir()
        for d in disable:
            (etc / d).write_text("")
        body = INITD.read_text().replace("/usr/local/sbin/", f"{tmp}/").replace("/etc/lynx/", f"{etc}/")
        script = tmp / "run.sh"
        script.write_text("ebegin(){ :; }\neend(){ return $1; }\neinfo(){ :; }\n" + body.split("\n", 1)[1]
                          + "\nstart\necho rc=$?\n")
        r = subprocess.run(["sh", str(script)], capture_output=True, text=True, env=dict(os.environ))
        calls = log.read_text().splitlines() if log.exists() else []
        return r, calls

    def test_syntax_and_principle_10(self):
        self.assertEqual(subprocess.run(["sh", "-n", str(INITD)]).returncode, 0)
        code = "\n".join(l for l in INITD.read_text().splitlines() if not l.lstrip().startswith("#"))
        self.assertIsNone(re.search(r"\b(reboot|poweroff|halt|shutdown)\b|-P INPUT|OUTPUT|FORWARD|(trial|legacy) confirm", code))

    def test_loads_both_with_long_revert(self):
        r, calls = self.run_start()
        self.assertIn("rc=0", r.stdout)
        self.assertEqual(calls, ["lynx-sysctl-trial enable delay=1200", "lynx-firewall-legacy enable delay=1200"])

    def test_global_and_piece_disable(self):
        self.assertEqual(self.run_start(disable=["hardening.disable"])[1], [])
        self.assertEqual(self.run_start(disable=["hardening-firewall.disable"])[1], ["lynx-sysctl-trial enable delay=1200"])
        self.assertEqual(self.run_start(disable=["hardening-sysctl.disable"])[1], ["lynx-firewall-legacy enable delay=1200"])

    def test_one_failure_does_not_block_the_other_or_boot(self):
        r, calls = self.run_start(fail=["lynx-sysctl-trial"])
        self.assertIn("rc=0", r.stdout)
        self.assertEqual(len(calls), 2)


class ConfirmTest(unittest.TestCase):
    def fake(self, rc, out=""):
        return mock.patch.object(conf.subprocess, "run", return_value=mock.Mock(returncode=rc, stdout=out, stderr=""))

    def test_unreachable_is_not_an_error(self):
        with self.fake(255), mock.patch.object(conf, "ssh_argv", return_value=["ssh"]):
            self.assertEqual(conf.main(), 0)

    def test_confirmed(self):
        with self.fake(0, "sysctl=confirmed firewall=confirmed\n"), mock.patch.object(conf, "ssh_argv", return_value=["ssh"]):
            self.assertEqual(conf.main(), 0)

    def test_confirm_failure_is_reported(self):
        with self.fake(0, "sysctl=active firewall=confirm-failed\n"), mock.patch.object(conf, "ssh_argv", return_value=["ssh"]):
            self.assertEqual(conf.main(), 1)

    def test_remote_only_confirms_pending(self):
        self.assertIn("pending) /usr/local/sbin/lynx-firewall-legacy confirm", conf.REMOTE)
        self.assertNotRegex(conf.REMOTE, r"\b(enable|disable|reboot)\b")

    def test_remote_shell_parses(self):
        self.assertEqual(subprocess.run(["sh", "-n"], input=conf.REMOTE, text=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
