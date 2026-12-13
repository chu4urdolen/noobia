"""Offline contract for Iris's Neo agent catalogue adapter."""

import json
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from build_agent_tools import build
from agent_tool import validate

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "common/autonomy"))
from tool_registry import ToolRegistry  # noqa: E402


class AgentToolsTest(unittest.TestCase):
    def test_build_discovers_all_catalogue_tools(self):
        catalogue = json.loads((HERE / "iris_tools.json").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            stage = build(Path(tmp))
            manifest = (stage / "MANIFEST.json").read_bytes()
            self.assertTrue(stage.name.endswith(hashlib.sha256(manifest).hexdigest()[:12]))
            reg = ToolRegistry([stage / "var/lib/noobia/tools"])
            self.assertEqual(set(reg.discover()), {t["name"] for t in catalogue["tools"]})
            self.assertEqual(len(json.loads(manifest)["files"]), 3 + 2 * len(catalogue["tools"]))
            # Stage F flashed 0.8.0-guardian (2026-12-13): the guardian tools are no longer planned.
            self.assertNotIn("planned", reg.discover()["iris_observe"]["description"])
            with self.assertRaises(FileExistsError):
                build(Path(tmp))

    def test_planned_tool_answers_without_calling_the_firmware(self):
        import iris_tools
        tool = {"status": "planned", "nrp": {"function": "FUTURE_FN"}, "inputSchema": {"properties": {}}}
        answer = json.loads(iris_tools._nrp_handler(tool, {"299": {"name": "FUTURE_FN"}})({}))
        self.assertEqual((answer["ok"], answer["status"]), (False, "planned"))
        self.assertIn("function 299", answer["detail"])

    def test_existing_tool_without_a_broker_fails_clearly(self):
        env = os.environ.copy()
        env["IRIS_NRP_SOCKET"] = "/nonexistent/iris.sock"
        proc = subprocess.run([sys.executable, str(HERE / "agent_tool.py"), "iris_observe"],
                              input="{}", text=True, capture_output=True, timeout=5, env=env)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("unavailable", proc.stdout + proc.stderr)

    def test_local_casebook_and_argument_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["IRIS_CASEBOOK"] = str(Path(tmp) / "casebook.sqlite3")
            proc = subprocess.run([sys.executable, str(HERE / "agent_tool.py"), "iris_case_open"],
                                  input=json.dumps({"title": "An odd light"}), text=True,
                                  capture_output=True, timeout=5, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)["case_id"], 1)
            self.assertTrue(Path(env["IRIS_CASEBOOK"]).is_file())
        self.assertRaises(ValueError, validate, {"properties": {"n": {"type": "integer", "minimum": 1}},
                                                "additionalProperties": False}, {"n": 0})
        self.assertRaises(ValueError, validate, {"properties": {}, "additionalProperties": False},
                          {"unexpected": 1})


if __name__ == "__main__":
    unittest.main()
