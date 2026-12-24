#!/usr/bin/env python3
"""Offline tests for config_snapshot.py: the REMOTE script runs locally on a fake machine tree; no SSH."""
from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config_snapshot as cs  # noqa: E402


class LocalMachine:
    """Runs the REMOTE script with python3 here, as the machine would."""

    def __init__(self, profile):
        self.profile = profile

    def __call__(self, mode):
        arg = base64.b64encode(json.dumps(self.profile).encode()).decode()
        argv = [sys.executable, "-", arg] + (["manifest"] if mode == "manifest" else [])
        r = subprocess.run(argv, input=cs.REMOTE.encode(), capture_output=True, timeout=30, check=True)
        return r.stdout


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.etc = root / "etc"; (self.etc / "sub").mkdir(parents=True)
        (self.etc / "noob.json").write_text('{"name": "test"}')
        (self.etc / "wifi.conf").write_text("ssid=x\n")
        (self.etc / "sub" / "deep.conf").write_text("never read: folders are one level deep\n")
        db = root / "r.db"
        con = sqlite3.connect(db); con.execute("CREATE TABLE r (id INTEGER)"); con.commit(); con.close()
        self.profile = {"name": "test", "ssh": "unused", "store": str(root / "store"), "tmp": str(root),
                        "dirs": [str(self.etc)], "files": [str(root / "missing.json")],
                        "globs": [str(self.etc / "*.conf")], "sqlite": [str(db)],
                        "essentials": [str(self.etc / "noob.json")], "keep": 2}
        self.s = cs.Snapshots(self.profile, remote_fn=LocalMachine(self.profile))

    def test_pinned_host_and_named_files_only(self):
        profile = dict(self.profile, hostname="other.invalid", regular_only=True)
        with self.assertRaises(subprocess.CalledProcessError):
            LocalMachine(profile)("manifest")
        profile["hostname"] = os.uname().nodename
        (self.etc / "link").symlink_to(self.etc / "wifi.conf")
        with self.assertRaises(subprocess.CalledProcessError):
            LocalMachine(profile)("manifest")
        (self.etc / "link").unlink()
        profile.update(require_complete=True, essentials=["/nonexistent"])
        with self.assertRaises(RuntimeError):
            cs.Snapshots(profile, remote_fn=LocalMachine(profile)).snapshot()
        self.assertFalse(self.s.kept())
        rose = cs.load_profile("rose")
        self.assertEqual(rose["files"], rose["essentials"])
        self.assertEqual(len(rose["files"]), 5)
        self.assertFalse(any(rose.get(k) for k in ("dirs", "globs", "sqlite")))

    def tearDown(self):
        self.tmp.cleanup()

    def test_snapshot_keeps_only_changes_and_prunes(self):
        first = self.s.snapshot()
        self.assertEqual(first["result"], "kept")
        self.assertEqual(first["files"], 3)                       # noob.json, wifi.conf, r.db; not sub/deep
        self.assertEqual(self.s.snapshot()["result"], "unchanged")
        store = Path(self.profile["store"])
        self.assertEqual(oct(store.stat().st_mode & 0o777), "0o700")
        self.assertEqual(oct(self.s.kept()[0].stat().st_mode & 0o777), "0o600")
        for i in range(3):
            (self.etc / "wifi.conf").write_text(f"ssid={i}\n")
            os.utime(self.etc / "wifi.conf")
            res = self.s.snapshot(force=True)
            import time; time.sleep(1.1)                          # names carry the second
        self.assertEqual(len(self.s.kept()), 2)
        self.assertEqual(res["changes_since_previous"]["changed"], [str(self.etc / "wifi.conf").lstrip("/")])

    def test_diff_before_any_snapshot_fails_cleanly(self):
        self.assertFalse(self.s.diff()["ok"])

    def test_the_drill_notices_a_changed_archive(self):
        self.s.snapshot()
        kept = self.s.kept()[-1]
        with tarfile.open(kept, "r:gz") as tar:
            members = {m.name: tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}
        name = str(self.etc / "noob.json").lstrip("/")
        members[name] = b"tampered"
        with tarfile.open(kept, "w:gz") as tar:
            for key, data in members.items():
                info = tarfile.TarInfo(key)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        drill = self.s.drill()
        self.assertFalse(drill["ok"])
        self.assertIn(f"hash mismatch {name}", drill["problems"])

    def test_the_remote_script_only_reads_and_never_walks_a_tree(self):
        for bad in ("os.walk", "rglob", "recursive=True", "shutil.rmtree", "os.system", "Popen", "reboot"):
            self.assertNotIn(bad, cs.REMOTE)
        # one command, only on systemd machines, and it only lists units
        self.assertEqual(cs.REMOTE.count("subprocess.run("), 1)
        self.assertIn('subprocess.run(["systemctl", "list-unit-files"', cs.REMOTE)

    def test_diff_and_drill(self):
        self.s.snapshot()
        self.assertTrue(self.s.diff()["unchanged"])
        (self.etc / "new.conf").write_text("x")
        d = self.s.diff()
        self.assertEqual(d["added"], [str(self.etc / "new.conf").lstrip("/")])
        drill = self.s.drill()
        self.assertTrue(drill["ok"], drill)
        self.assertEqual(list(drill["sqlite_tables"].values()), [1])

    def test_drill_names_a_missing_essential(self):
        self.profile["essentials"] = ["etc/never-there.json"]
        self.s.snapshot()
        drill = self.s.drill()
        self.assertFalse(drill["ok"])
        self.assertIn("essential missing etc/never-there.json", drill["problems"])

    def test_profiles_in_repo_load(self):
        for p in sorted(cs.PROFILES.glob("*.json")):
            prof = cs.load_profile(str(p))
            self.assertNotIn("..", prof["store"])
            self.assertTrue(prof["store"].split("/")[1] in ("backups", "private"), prof["store"])


if __name__ == "__main__":
    unittest.main()
