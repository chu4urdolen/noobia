"""lynx-power-mode under BusyBox sh with a fake OpenRC: a crashed service comes back.

OpenRC counts a crashed service as started, so `rc-service X start` does nothing.
The fake rc-service below keeps that rule, so the test fails on the old script
(lynx-spectrum stayed dead after the 2026-12-08 heat event) and passes on the fix.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "lynx-power-mode.sh"
BUSYBOX = shutil.which("busybox")

FAKE_RC = r"""#!/bin/sh
# fake rc-service: state files hold started / stopped / crashed
f="$STATE/$1"; s=$(cat "$f" 2>/dev/null || echo stopped)
echo "$1 $2" >> "$STATE/calls"
case "$2" in
  status) echo " * status: $s"; [ "$s" = started ] && exit 0; [ "$s" = crashed ] && exit 32; exit 3 ;;
  start)  [ "$s" = stopped ] && echo started > "$f"; exit 0 ;;
  stop)   echo stopped > "$f"; exit 0 ;;
  zap)    echo stopped > "$f"; exit 0 ;;
esac
"""


@unittest.skipUnless(BUSYBOX, "busybox not installed")
class PowerModeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.state = self.tmp / "state"
        self.state.mkdir()
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "rc-service"
        fake.write_text(FAKE_RC)
        fake.chmod(0o755)
        text = SCRIPT.read_text()
        text = text.replace("/var/lib/noobia/power-mode", str(self.tmp / "power-mode"))
        text = text.replace("/run/lynx", str(self.tmp / "run"))
        text = text.replace("/bin/busybox logger", "true")
        self.script = self.tmp / "lynx-power-mode"
        self.script.write_text(text)
        self.env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "STATE": str(self.state)}

    def run_mode(self, *args):
        return subprocess.run([BUSYBOX, "sh", str(self.script), *args], env=self.env,
                              capture_output=True, text=True, timeout=30)

    def state_of(self, service):
        return (self.state / service).read_text().strip()

    def test_active_brings_back_a_crashed_service(self):
        (self.state / "lynx-spectrum").write_text("crashed\n")
        done = self.run_mode("active")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.state_of("lynx-spectrum"), "started")
        self.assertIn("lynx-spectrum had crashed", done.stdout)

    def test_debug_brings_back_a_crashed_service(self):
        (self.state / "lynx-spectrum").write_text("crashed\n")
        self.run_mode("debug")
        self.assertEqual(self.state_of("lynx-spectrum"), "started")

    def test_running_services_are_not_touched(self):
        (self.state / "lynx-senses").write_text("started\n")
        self.run_mode("active")
        calls = (self.state / "calls").read_text().splitlines()
        self.assertNotIn("lynx-senses zap", calls)
        self.assertNotIn("lynx-senses stop", calls)
        self.assertEqual(self.state_of("lynx-senses"), "started")

    def test_saving_then_active_round_trip(self):
        self.run_mode("active")
        self.run_mode("saving", "heat")
        self.assertEqual(self.state_of("lynx-spectrum"), "stopped")
        self.assertEqual(self.state_of("lynx-media"), "started")   # always-on stays
        self.run_mode("active")
        self.assertEqual(self.state_of("lynx-spectrum"), "started")


if __name__ == "__main__":
    unittest.main()
