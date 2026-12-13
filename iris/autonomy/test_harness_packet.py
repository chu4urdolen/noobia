"""Tests for Iris's Stage I3/T4 harness packet builder."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "common" / "autonomy"))
sys.path.insert(0, str(REPO / "common" / "autonomy" / "agent"))

import build_harness_packet as bhp  # noqa: E402
from noob import Noob  # noqa: E402
from worker import WorkerSettings  # noqa: E402


class HarnessPacketTest(unittest.TestCase):
    def test_senses_lines_reach_the_harness_view_reader(self):
        # 2026-12-13: iris-senses wrote bare "NOOBIA P15 ..." lines; the file view keeps only
        # lines tagged noobia-sense, so the harness saw nothing and never reacted.
        from views import ViewReader
        src = bhp._senses_launcher()
        head = src.split("def main():")[0]
        head = head.replace("import sense as sense_lib\n", "")
        head = head.replace("from iris_readers import NrpBrokerClient, build_iris_scheduler\n", "")
        with tempfile.TemporaryDirectory() as tmp:
            view = Path(tmp) / "senses.log"
            ns = {}
            exec(head, ns)
            ns["VIEW"] = view
            ns["sense_lib"] = type("S", (), {"format_line": staticmethod(
                lambda p, s, e, f, t: f"NOOBIA P{p} {s} {e} | {t}")})
            reader = ViewReader("noobia-sense", backend="file", log_file=view)
            ns["_FileSense"]().emit(15, "iris_env", "light_change", {}, "Light shifted")
            self.assertEqual(reader.read_new(), ["NOOBIA P15 iris_env light_change | Light shifted"])

    def test_build_manifest_hashes_and_packet_apply_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "stage"
            stage = bhp.build(out)
            manifest_path = stage / "MANIFEST.json"
            self.assertTrue(manifest_path.is_file())
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["packet"], "iris-harness-v1")
            paths = {entry["path"] for entry in manifest["files"]}
            # Key runtime, config, launcher, and unit files must be present
            for required in (
                "home/iris/noobia/autonomy/noob.py",
                "home/iris/noobia/autonomy/autonomyd.py",
                "home/iris/noobia/autonomy/agent/worker.py",
                "home/iris/noobia/autonomy/agent/replay.py",
                "home/iris/noobia/autonomy/agent/action_ledger.py",
                "home/iris/noobia/iris_readers.py",
                "home/iris/iris-noobia/noob.json",
                "home/iris/iris-noobia/bin/iris-agent-worker",
                "home/iris/iris-noobia/bin/iris-autonomyd",
                "home/iris/.config/systemd/user/iris-agent-worker.service",
                "home/iris/.config/systemd/user/iris-autonomyd.service",
            ):
                self.assertIn(required, paths)
            # No test files should be packaged
            self.assertFalse(any("/test_" in p for p in paths))
            # Every manifest hash and mode matches staged file
            for entry in manifest["files"]:
                fp = stage / entry["path"]
                self.assertTrue(fp.is_file(), entry["path"])
                self.assertEqual(hashlib.sha256(fp.read_bytes()).hexdigest(), entry["sha256"])

            # Exercise real packet_apply.py install + rollback into a scratch root
            root = Path(tmp) / "root"
            state = Path(tmp) / "state"
            root.mkdir()
            apply_py = REPO / "common" / "tools" / "packet_apply.py"
            res = subprocess.run(
                [sys.executable, str(apply_py), "--state", str(state), "install",
                 str(manifest_path), "--from", str(stage), "--root", str(root)],
                capture_output=True, text=True, check=True,
            )
            receipt = json.loads(res.stdout)
            self.assertTrue(receipt["ok"])
            self.assertTrue((root / "home/iris/iris-noobia/noob.json").is_file())

            rb = subprocess.run(
                [sys.executable, str(apply_py), "--state", str(state), "rollback",
                 "iris-harness-v1", "--root", str(root)],
                capture_output=True, text=True, check=True,
            )
            self.assertTrue(json.loads(rb.stdout)["ok"])
            self.assertFalse((root / "home/iris/iris-noobia/noob.json").exists())

    def test_noob_config_loads_with_worker_settings_and_replay(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            stage = bhp.build(Path(tmp))
            cfg_path = stage / "home/iris/iris-noobia/noob.json"
            cb_path = stage / "home/iris/iris-noobia/CONTACT-BOOK.md"
            prev = os.environ.get("NOOBIA_CONTACT_BOOK")
            os.environ["NOOBIA_CONTACT_BOOK"] = str(cb_path)
            try:
                noob = Noob.load(cfg_path)
            finally:
                if prev is None:
                    os.environ.pop("NOOBIA_CONTACT_BOOK", None)
                else:
                    os.environ["NOOBIA_CONTACT_BOOK"] = prev
            self.assertEqual(noob.name, "iris")
            self.assertEqual(noob.url("brain"), "http://192.168.100.106:8080/v1")
            ws = WorkerSettings.from_noob(noob)
            self.assertEqual(ws.jobs, Path("/home/iris/iris-noobia/jobs"))
            self.assertEqual(ws.action_ledger, Path("/home/iris/iris-noobia/autonomy/action_ledger.db"))
            self.assertTrue(ws.replay_enabled)
            self.assertIsNone(ws.reply_url)  # aigel_enabled=False
            from agent import Settings as AgentSettings
            ag = AgentSettings.from_noob(noob)
            self.assertTrue(str(ag.audit).startswith("/home/iris/iris-noobia/"))
            self.assertTrue(str(ag.conversation_file).startswith("/home/iris/iris-noobia/"))

    def test_systemd_units_enforce_memory_caps_and_disable_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = bhp.build(Path(tmp))
            w = (stage / "home/iris/.config/systemd/user/iris-agent-worker.service").read_text()
            a = (stage / "home/iris/.config/systemd/user/iris-autonomyd.service").read_text()
            self.assertIn("MemoryMax=128M", w)
            self.assertIn("MemoryMax=96M", a)
            self.assertIn("ConditionPathExists=!/home/iris/iris-noobia/autonomy/disable", w)
            self.assertIn("ConditionPathExists=!/home/iris/iris-noobia/autonomy/disable", a)

    def test_staged_runtime_imports_cleanly_in_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = bhp.build(Path(tmp))
            noobia_root = stage / "home/iris/noobia"
            auton_root = noobia_root / "autonomy"
            code = (
                "import sys; "
                f"sys.path[:0] = [{str(noobia_root)!r}, {str(auton_root)!r}]; "
                "import autonomy.agent.agent; "
                "import autonomy.agent.worker; "
                "import autonomy.autonomyd; "
                "import iris_readers; "
                "print('IMPORTS_OK')"
            )
            res = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("IMPORTS_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
