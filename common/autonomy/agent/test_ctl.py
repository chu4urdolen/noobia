"""noob-agentctl (PLACEMENT C12): whole prompts, the queue commands, and the service per init system."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ctl  # noqa: E402


class CtlTest(unittest.TestCase):
    def run_ctl(self, args, stdin="", **override):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(stdin)), mock.patch.object(sys, "stdout", out), \
                mock.patch.object(sys, "stderr", err):
            code = ctl.main(args, **override)
        return code, out.getvalue(), err.getvalue()

    def test_long_prompt_is_kept_whole(self):
        with tempfile.TemporaryDirectory() as d:
            words = "a long thought " * 3000                     # 45000 characters
            code, out, _ = self.run_ctl(["submit"], words, jobs=d, init="systemd")
            self.assertEqual(code, 0)
            job = json.loads(out)
            self.assertEqual(job["chars"], len(words))
            stored = json.loads(next(Path(d).glob(f"{job['job_id']}*")).read_text())
            self.assertIn(words, json.dumps(stored, ensure_ascii=False).replace("\\n", "\n"))
            code, out, _ = self.run_ctl(["status", job["job_id"]], jobs=d, init="systemd")
            self.assertEqual(json.loads(out)["status"], "pending")
            code, out, _ = self.run_ctl(["result", job["job_id"]], jobs=d, init="systemd")
            self.assertEqual(code, 1)                                # not finished: an honest error
            code, out, _ = self.run_ctl(["cancel", job["job_id"]], jobs=d, init="systemd")
            self.assertTrue(json.loads(out)["cancelled"])

    def test_service_per_init_system(self):
        self.assertEqual(ctl.service_argv({"init": "openrc", "service": "lynx-agent-worker"}, "stop"),
                         ["/sbin/rc-service", "lynx-agent-worker", "stop"])
        self.assertEqual(ctl.service_argv({"init": "systemd", "service": "x"}, "start")[1:], ["start", "x"])

    def test_stop_writes_the_stop_file_and_start_removes_it(self):
        with tempfile.TemporaryDirectory() as d:
            stop = Path(d, "s", "stop")
            with mock.patch.object(ctl.subprocess, "run") as run:
                self.assertEqual(self.run_ctl(["stop"], stop=str(stop), init="systemd", service="w")[0], 0)
                self.assertTrue(stop.exists())
                self.assertEqual(self.run_ctl(["start"], stop=str(stop), init="systemd", service="w")[0], 0)
                self.assertFalse(stop.exists())
            self.assertEqual(run.call_args.args[0][1:], ["start", "w"])

    def test_environment_and_override(self):
        with mock.patch.dict(os.environ, {"NOOB_AGENT_JOBS": "/x/jobs", "NOOB_INIT": "openrc"}):
            self.assertEqual(ctl.settings()["jobs"], "/x/jobs")
            self.assertEqual(ctl.settings(jobs="/y")["jobs"], "/y")
            self.assertEqual(ctl.settings()["init"], "openrc")


if __name__ == "__main__":
    unittest.main()
