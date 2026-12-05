"""Offline tests for Lynx's bundle tools (run: python3 -m unittest test_bundles, from this folder)."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(NOOBIA / "common" / "autonomy"))
from tool_registry import ToolRegistry  # noqa: E402

BUNDLES = ("explore_airwaves", "check_my_body", "feel_the_room")


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.builtin = self.tmp / "agent-tools"
        self.dropin = self.tmp / "tools"
        self.builtin.mkdir()
        self.dropin.mkdir()
        for f in ("_lynx_bundle.py",) + tuple(f"{b}.py" for b in BUNDLES):
            shutil.copy(HERE / f, self.dropin / f)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def builtin_tool(self, name, body):
        (self.builtin / f"{name}.sh").write_text(body)

    def run_bundle(self, name, args):
        env = dict(os.environ, LYNX_AGENT_TOOLS_DIR=str(self.builtin), NOOBIA_TOOLS_DIR=str(self.dropin),
                   OPENAI_API_KEY="secret", SOME_KEY="secret")
        proc = subprocess.run([sys.executable, str(self.dropin / f"{name}.py")], input=json.dumps(args),
                              capture_output=True, text=True, timeout=80, env=env)
        return proc.returncode, json.loads(proc.stdout)

    def test_registry_offers_three_bundles_not_the_helper(self):
        found = ToolRegistry([self.dropin]).discover()
        self.assertEqual(set(found), set(BUNDLES))
        for name in BUNDLES:
            self.assertEqual(found[name]["timeout"], 62)
            self.assertIn("parts", found[name]["parameters"]["properties"])

    def test_parts_run_with_args_and_without_keys(self):
        self.builtin_tool("lynx_light_read", 'cat; echo; env | grep -c KEY || true\n')
        code, out = self.run_bundle("feel_the_room", {"parts": ["light"]})
        res = out["results"][0]
        self.assertEqual(code, 0)
        self.assertTrue(res["ok"])
        self.assertIn("{}", res["result"])
        self.assertTrue(res["result"].strip().endswith("0"), res["result"])  # no *KEY* variables reach parts

    def test_missing_and_failing_parts_are_reported_not_fatal(self):
        self.builtin_tool("lynx_light_read", 'echo \'{"ok": true, "lux": 3}\'\n')
        self.builtin_tool("lynx_proximity_read", 'echo boom >&2; exit 2\n')
        code, out = self.run_bundle("feel_the_room", {"parts": ["light", "proximity", "compass"]})
        self.assertEqual(code, 0)
        self.assertEqual(out["parts_ok"], ["light"])
        self.assertEqual(set(out["parts_failed"]), {"proximity", "compass"})
        self.assertEqual(out["results"][0]["result"], {"ok": True, "lux": 3})
        comp = [r for r in out["results"] if r["part"] == "compass"][0]
        self.assertEqual(comp["error"], "tool not installed")

    def test_parts_run_in_parallel(self):
        for t in ("lynx_light_read", "lynx_proximity_read", "lynx_magnetometer_read"):
            self.builtin_tool(t, "sleep 2; echo done\n")
        start = time.monotonic()
        code, out = self.run_bundle("feel_the_room", {"parts": ["light", "proximity", "compass"]})
        self.assertEqual(len(out["parts_ok"]), 3)
        self.assertLess(time.monotonic() - start, 5)

    def test_unknown_part_is_refused_with_choices(self):
        code, out = self.run_bundle("check_my_body", {"parts": ["soul"]})
        self.assertEqual(code, 1)
        self.assertIn("battery", out["error"])

    def test_default_and_more(self):
        code, out = self.run_bundle("explore_airwaves", {})
        self.assertEqual([r["part"] for r in out["results"]][:3], ["wifi", "rssi", "spectrum"])
        self.assertIn("lan_sweep", out["more"])
        self.assertNotIn("lan_sweep", [r["part"] for r in out["results"]])

    def test_dropin_parts_run_with_python(self):
        (self.dropin / "read_uptime.py").write_text("import json,sys; print(json.dumps({'up': 5, 'args': json.load(sys.stdin)}))\n")
        code, out = self.run_bundle("check_my_body", {"parts": ["uptime"]})
        self.assertEqual(out["results"][0]["result"], {"up": 5, "args": {}})

    def test_big_output_is_clipped(self):
        self.builtin_tool("lynx_light_read", "head -c 50000 /dev/zero | tr '\\0' a\n")
        code, out = self.run_bundle("feel_the_room", {"parts": ["light"]})
        self.assertLess(len(json.dumps(out)), 16384)
        self.assertTrue(out["results"][0]["result"].endswith("[cut]"))

    def test_every_part_tool_name_is_valid(self):
        for name in BUNDLES:
            sys.path.insert(0, str(HERE))
            mod = __import__(name)
            self.assertTrue(set(mod.DEFAULT) <= set(mod.PARTS))
            for part, (tool, args, timeout) in mod.PARTS.items():
                self.assertRegex(tool, r"^[a-z][a-z0-9_]{0,63}$")
                self.assertLessEqual(timeout, 45)
                self.assertIsInstance(args, dict)


if __name__ == "__main__":
    unittest.main()
