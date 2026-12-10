#!/usr/bin/env python3
"""Offline tests for lynx_config_snapshot.py: no phone contact (remote() is replaced)."""

import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lynx_config_snapshot as snap  # noqa: E402


def make_tar(files: dict) -> bytes:
    db_path = Path(tempfile.mkdtemp()) / "r.db"
    con = sqlite3.connect(db_path)
    con.execute("CREATE TABLE reflexes (id INTEGER)")
    con.commit()
    con.close()
    entries = dict(files)
    entries["var/lib/noobia/reflex/reflexes.db"] = db_path.read_bytes()
    man = {k: hashlib.sha256(v).hexdigest() for k, v in entries.items()}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for k, v in list(entries.items()) + [("MANIFEST.json", json.dumps({"files": man}).encode())]:
            ti = tarfile.TarInfo(k)
            ti.size = len(v)
            tar.addfile(ti, io.BytesIO(v))
    return buf.getvalue()


BASE = {"etc/noobia/noob.json": b"{}", "etc/lynx/wpa_supplicant.conf": b"secret",
        "var/lib/noobia/autonomy/patterns.json": b'{"store": []}'}


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.store = Path(tempfile.mkdtemp()) / "store"
        self.p = mock.patch.object(snap, "STORE", self.store)
        self.p.start()
        self.args = mock.Mock(ip="x", port="2222", force=False)

    def tearDown(self):
        self.p.stop()

    def take(self, files):
        with mock.patch.object(snap, "remote", return_value=make_tar(files)):
            return snap.cmd_snapshot(self.args)

    def test_keeps_first_then_dedups_then_reports_changes(self):
        self.assertEqual(self.take(BASE)["result"], "kept")
        self.assertEqual(self.take(BASE)["result"], "unchanged")
        changed = dict(BASE, **{"etc/lynx/guards.conf": b"x"})
        changed["etc/noobia/noob.json"] = b'{"a": 1}'
        r = self.take(changed)
        self.assertEqual(r["result"], "kept")
        self.assertEqual(r["changes_since_previous"]["added"], ["etc/lynx/guards.conf"])
        self.assertEqual(r["changes_since_previous"]["changed"], ["etc/noobia/noob.json"])

    def test_private_modes(self):
        self.take(BASE)
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o700)
        f = snap.kept()[-1]
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)

    def test_drill_passes_and_cleans_up(self):
        self.take(BASE)
        r = snap.cmd_drill(self.args)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["files_verified"], 4)
        self.assertEqual([p for p in self.store.iterdir() if p.name.startswith(".drill")], [])

    def test_drill_catches_tamper_and_missing_essential(self):
        self.take({k: v for k, v in BASE.items() if "wpa" not in k})
        f = snap.kept()[-1]
        with tarfile.open(f, "r:gz") as tar:
            members = {m.name: tar.extractfile(m).read() for m in tar.getmembers()}
        members["etc/noobia/noob.json"] = b"tampered"
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for k, v in members.items():
                ti = tarfile.TarInfo(k)
                ti.size = len(v)
                tar.addfile(ti, io.BytesIO(v))
        f.write_bytes(buf.getvalue())
        r = snap.cmd_drill(self.args)
        self.assertFalse(r["ok"])
        self.assertIn("hash mismatch etc/noobia/noob.json", r["problems"])
        self.assertIn("essential missing etc/lynx/wpa_supplicant.conf", r["problems"])

    def test_diff_without_snapshot_fails_cleanly(self):
        self.assertFalse(snap.cmd_diff(self.args)["ok"])

    def test_prune_keeps_last_n(self):
        with mock.patch.object(snap, "KEEP", 2):
            for i in range(4):
                with mock.patch.object(snap.time, "strftime", return_value=f"2026121{i}T000000Z"):
                    self.take(dict(BASE, **{"etc/lynx/n": str(i).encode()}))
        self.assertEqual(len(snap.kept()), 2)

    def test_remote_script_is_read_only_and_not_recursive(self):
        code = snap.REMOTE
        for bad in ("os.walk", "rglob", "recursive=True", "shutil.rmtree", "subprocess", "reboot"):
            self.assertNotIn(bad, code)
        compile(code, "remote", "exec")


if __name__ == "__main__":
    unittest.main()
