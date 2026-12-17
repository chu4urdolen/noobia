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

from common.autonomy.services.dushich_helper.service import (
    DushichJobStore,
    _kind_instructions,
    make_server,
)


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


class TestVMAuthoringKind(unittest.TestCase):
    """kind='vm': draft-only NoobRuntime VM programs (Iris #1502)."""

    def _server(self, root, fake_runner):
        key_file = root / "key"
        key_file.write_text("secret-token-123\n", encoding="utf-8")
        store = DushichJobStore(work_root=root / "work", runner=fake_runner)
        server = make_server("127.0.0.1", 0, store, key_file=key_file)
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        return store, server

    def test_vm_kind_accepted_and_reaches_runner(self):
        seen = {}

        def fake_runner(noob, job_id, task, ctx, workdir, timeout_s, **kwargs):
            workdir.mkdir(parents=True, exist_ok=True)
            (workdir / "gentle_pulse.hex").write_text("01 00 00 00\n", encoding="utf-8")
            (workdir / "gentle_pulse.asm.txt").write_text("; annotated listing\n", encoding="utf-8")
            (workdir / "LOAD_PLAN.md").write_text("# LOAD_PLAN (DRAFT ONLY)\n", encoding="utf-8")
            seen["kind"] = kwargs.get("kind")
            seen["timeout_s"] = timeout_s
            return {"ok": True, "summary": f"DRAFT-ONLY vm draft for {noob}", "files": []}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store, server = self._server(root, fake_runner)
            try:
                base = f"http://127.0.0.1:{server.server_address[1]}"
                hdrs = {"Content-Type": "application/json", "Authorization": "Bearer secret-token-123"}
                req = urllib.request.Request(
                    f"{base}/jobs",
                    data=json.dumps({
                        "noob": "iris",
                        "task": "a gentle light pulse when the distance sensor notices something new",
                        "kind": "vm",
                    }).encode(),
                    headers=hdrs,
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=3) as r:
                    self.assertEqual(r.status, 202)
                    job_id = json.loads(r.read())["job_id"]
                for _ in range(30):
                    req_g = urllib.request.Request(f"{base}/jobs/{job_id}", headers=hdrs)
                    with urllib.request.urlopen(req_g, timeout=3) as r:
                        final = json.loads(r.read())
                    if final["status"] in ("done", "failed"):
                        break
                    time.sleep(0.05)
                self.assertEqual(final["status"], "done")
                self.assertEqual(final["kind"], "vm")
                self.assertEqual(seen.get("kind"), "vm")
                self.assertGreater(seen.get("timeout_s", 0), store.timeout_s)
                self.assertEqual(seen.get("timeout_s"), store.vm_timeout_s)
            finally:
                server.shutdown()
                server.server_close()
                store.close()

    def test_vm_instructions_are_draft_only(self):
        lines = _kind_instructions("vm")
        joined = "\n".join(lines).lower()
        self.assertIn("draft-only", joined)
        self.assertIn("load_plan.md", joined)
        self.assertIn(".hex", joined)
        self.assertIn("asm.txt", joined)
        self.assertIn("noob_vm_asm.py", joined)
        self.assertIn("vm.md", joined)
        self.assertIn("first draft early", joined)
        self.assertIn("never load, flash, reboot", joined)

    def test_unknown_kind_still_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store, server = self._server(root, lambda *a, **k: {"ok": True, "files": []})
            try:
                base = f"http://127.0.0.1:{server.server_address[1]}"
                hdrs = {"Content-Type": "application/json", "Authorization": "Bearer secret-token-123"}
                req = urllib.request.Request(
                    f"{base}/jobs",
                    data=json.dumps({"noob": "iris", "task": "anything", "kind": "vmm"}).encode(),
                    headers=hdrs,
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_err:
                    urllib.request.urlopen(req, timeout=3)
                self.assertEqual(ctx_err.exception.code, 400)
            finally:
                server.shutdown()
                server.server_close()
                store.close()

    def test_ask_dushich_header_offers_vm(self):
        src = Path(__file__).resolve().parents[2] / "tools" / "ask_dushich.py"
        header = json.loads(src.read_text(encoding="utf-8").splitlines()[1][len("# NOOBIA_TOOL: "):])
        kinds = header["parameters"]["properties"]["kind"]["enum"]
        self.assertIn("vm", kinds)
        self.assertIn("draft-only", header["parameters"]["properties"]["kind"]["description"].lower())


if __name__ == "__main__":
    unittest.main()
