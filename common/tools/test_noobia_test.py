"""noobia-test finds and judges tests correctly, and its sandbox really keeps writes and the network away."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import unittest

spec = importlib.util.spec_from_file_location("noobia_runner", Path(__file__).with_name("noobia_test.py"))
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class NoobiaTest(unittest.TestCase):
    def test_choosing_files(self):
        files = runner.test_files(["common/tools"])
        self.assertIn("common/tools/test_noobia_test.py", files)
        self.assertTrue(all(f.startswith("common/tools/") for f in files))
        self.assertEqual(runner.test_files(["common/tools/test_forge_db.py"]), ["common/tools/test_forge_db.py"])
        with self.assertRaises(ValueError):
            runner.test_files(["no/such/folder"])

    @unittest.skipIf(os.environ.get("NOOBIA_TEST_SANDBOX") or not shutil.which("bwrap"), "cannot nest the sandbox")
    def test_sandbox(self):
        probe = runner.NOOBIA / "common/tools/.sandbox-probe"
        script = f"echo x > {probe} && cat {probe}; echo x > /etc/probe; ls /sys/class/net /proc/net/route; cat /proc/net/route | wc -l"
        out = subprocess.run(runner.sandbox(["sh", "-c", script]), capture_output=True, text=True, timeout=20)
        self.assertTrue(out.stdout.startswith("x\n"), out)     # a test can write in /noobia ...
        self.assertFalse(probe.exists())                        # ... and it never arrives
        self.assertIn("Read-only", out.stderr)
        self.assertEqual(out.stdout.split()[-1], "1")           # no network route, only the header


if __name__ == "__main__":
    unittest.main()
