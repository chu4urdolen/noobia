#!/usr/bin/env python3
"""Offline: lynx-charge-guard drives a fake MP2650 (never touches Lynx)."""
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

GUARD = Path(__file__).resolve().parent / "lynx-charge-guard.sh"
BUSYBOX = "/bin/busybox"


@unittest.skipUnless(os.path.exists(BUSYBOX), "needs busybox")
class GuardMp2650Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.mp = root / "mp2650"
        self.mp.mkdir()
        (self.mp / "charge_current_ma").write_text("300\n")
        (self.mp / "original_charge_current_ma").write_text("300\n")
        self.gauge = root / "gauge"
        self.disable = root / "disable"
        self.set_temp(34000)
        self.env = dict(os.environ, CHARGE_GUARD_MP2650=str(self.mp),
                        CHARGE_GUARD_GAUGE=str(self.gauge),
                        CHARGE_GUARD_CHG=str(root / "no-mt6375"),
                        CHARGE_GUARD_STATE=str(root / "state"),
                        CHARGE_GUARD_DISABLE=str(self.disable),
                        CHARGE_GUARD_INTERVAL="0.05", CHARGE_GUARD_READS="2")
        self.proc = None

    def tearDown(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        self.tmp.cleanup()

    def set_temp(self, mc):
        self.gauge.write_text(f"temperature_millidegrees_celsius={mc}\ntemperature_error=0\n")

    def current(self):
        return int((self.mp / "charge_current_ma").read_text())

    def wait_for(self, value, timeout=5.0):
        end = time.time() + timeout
        while time.time() < end:
            if self.current() == value:
                return True
            time.sleep(0.02)
        self.fail(f"charge_current_ma stayed {self.current()}, wanted {value}")

    def start(self):
        self.proc = subprocess.Popen([BUSYBOX, "sh", str(GUARD), "--watch"], env=self.env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def test_cool_start_raises_to_normal_then_steps_down_and_restores(self):
        self.start()
        self.wait_for(600)
        self.set_temp(38500)
        self.wait_for(300)
        self.set_temp(42500)
        self.wait_for(100)       # level 2 then 3
        self.set_temp(33000)
        self.wait_for(600)       # hysteresis back up to level 0
        self.proc.send_signal(signal.SIGTERM)
        self.proc.wait(timeout=5)
        self.assertEqual(self.current(), 300)   # original restored on exit

    def test_warm_start_begins_at_lowest(self):
        self.set_temp(39000)
        self.start()
        self.wait_for(100)

    def test_disable_restores_and_reenable_is_cautious(self):
        self.start()
        self.wait_for(600)
        self.disable.touch()
        self.wait_for(300)
        self.disable.unlink()
        self.wait_for(100)       # re-enabled at level 3
        self.wait_for(600)       # cool battery: steps back up

    def test_disabled_at_start_only_restores(self):
        self.disable.touch()
        (self.mp / "charge_current_ma").write_text("600\n")
        self.start()
        self.wait_for(300)


if __name__ == "__main__":
    unittest.main()
