#!/usr/bin/env python3
"""Unit tests for common/autonomy/services/dushich_helper/service.py."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from common.autonomy.services.dushich_helper.service import DushichJobStore, make_server


class TestDushichHelperService(unittest.TestCase):
    def test_auth_submit_poll_and_code_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key_file = root / "key"
            key_file.write_text("secret-token-123\n", encoding="utf-8")

            def fake_runner(noob, job_id, task, ctx, workdir, timeout_s):
                workdir.mkdir(parents=True, exist_ok=True)
                (workdir / "hello.py").write_text("print('hello from dushich')\n", encoding="utf-8")
                return {"ok": True, "summary": f"Built hello.py for {noob}", "files": ["hello.py"]}

            store = DushichJobStore(work_root=root / "work", runner=fake_runner)
            server = make_server("127.0.0.1", 0, store, key_file=key_file)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{port}"
                # Health is open
                with urllib.request.urlopen(f"{base}/health", timeout=3) as r:
                    self.assertEqual(json.loads(r.read())["status"], "ok")

                # Unauthorized POST rejected
                req_noauth = urllib.request.Request(
                    f"{base}/jobs",
                    data=json.dumps({"noob": "lynx", "task": "write hello"}).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_err:
                    urllib.request.urlopen(req_noauth, timeout=3)
                self.assertEqual(ctx_err.exception.code, 401)

                # Authorized POST returns 202 with job_id
                hdrs = {"Content-Type": "application/json", "Authorization": "Bearer secret-token-123"}
                req = urllib.request.Request(
                    f"{base}/jobs",
                    data=json.dumps({"noob": "lynx", "task": "write hello.py"}).encode(),
                    headers=hdrs,
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=3) as r:
                    self.assertEqual(r.status, 202)
                    created = json.loads(r.read())
                job_id = created["job_id"]

                # Poll until done
                final = None
                for _ in range(30):
                    req_g = urllib.request.Request(f"{base}/jobs/{job_id}?include_code=1", headers=hdrs)
                    with urllib.request.urlopen(req_g, timeout=3) as r:
                        final = json.loads(r.read())
                    if final["status"] in ("done", "failed"):
                        break
                    time.sleep(0.05)

                self.assertIsNotNone(final)
                self.assertEqual(final["status"], "done")
                self.assertIn("Built hello.py for lynx", final["summary"])
                self.assertEqual(final["files"], ["hello.py"])
                self.assertIn("hello from dushich", final["code"]["hello.py"])
            finally:
                server.shutdown()
                server.server_close()
                store.close()


if __name__ == "__main__":
    unittest.main()
