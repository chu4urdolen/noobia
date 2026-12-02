#!/usr/bin/env python3
"""End-to-end unit test for plug-and-play dushich_client + drop-in ask_dushich tool."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest

from common.autonomy.services.dushich_helper.service import DushichJobStore, make_server
from common.autonomy.tool_registry import ToolRegistry


class TestDushichClientDropin(unittest.TestCase):
    def test_dropin_ask_dushich_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key_file = root / "key"
            key_file.write_text("test-bearer-999\n", encoding="utf-8")

            def fake_runner(noob, job_id, task, ctx, workdir, timeout_s):
                workdir.mkdir(parents=True, exist_ok=True)
                (workdir / "tool.py").write_text("print('ok')\n", encoding="utf-8")
                return {"ok": True, "summary": f"Done for {noob}: {task}", "files": ["tool.py"]}

            store = DushichJobStore(work_root=root / "work", runner=fake_runner)
            server = make_server("127.0.0.1", 0, store, key_file=key_file)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            old_env = {k: os.environ.get(k) for k in ("NOOBIA_NOOB_NAME", "NOOBIA_DUSHICH_URL", "NOOBIA_DUSHICH_KEY")}
            try:
                tools_dir = root / "tools"
                tools_dir.mkdir()
                shutil.copy("/noobia/common/autonomy/tools/ask_dushich.py", tools_dir / "ask_dushich.py")
                os.environ["NOOBIA_NOOB_NAME"] = "lynx"
                os.environ["NOOBIA_DUSHICH_URL"] = f"http://127.0.0.1:{port}"
                os.environ["NOOBIA_DUSHICH_KEY"] = "test-bearer-999"

                reg = ToolRegistry([tools_dir])
                defs = reg.definitions()
                self.assertEqual([d["name"] for d in defs], ["ask_dushich"])

                sub = reg.run("ask_dushich", {"action": "code", "task": "write a tiny counter"})
                self.assertTrue(sub["ok"])
                job_id = sub["job_id"]

                res = None
                for _ in range(30):
                    res = reg.run("ask_dushich", {"action": "status", "job_id": job_id, "include_code": True})
                    if res.get("status") == "done":
                        break
                    time.sleep(0.05)
                self.assertEqual(res["status"], "done")
                self.assertIn("Done for lynx", res["summary"])
                self.assertEqual(res["files"], ["tool.py"])

                listed = reg.run("ask_dushich", {"action": "list"})
                self.assertTrue(listed["ok"])
                self.assertEqual(len(listed["jobs"]), 1)
            finally:
                for k, v in old_env.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
                server.shutdown()
                server.server_close()
                store.close()


if __name__ == "__main__":
    unittest.main()
