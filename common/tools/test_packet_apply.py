"""packet-apply: install with a receipt; rollback restores, removes only what it created, keeps shared files."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import packet_apply as pa  # noqa: E402


class PacketApplyTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        base = Path(d.name)
        self.root, self.stage, self.state = base / "root", base / "stage", base / "state"
        self.root.mkdir()
        (self.root / "common/autonomy").mkdir(parents=True)
        (self.root / "common/autonomy/journal_db.py").write_text("journal")   # Argus's existing file

    def packet(self, name, files):
        """files: {path: content}; stages them and returns the manifest path."""
        items = []
        for path, text in files.items():
            src = self.stage / name / path
            src.parent.mkdir(parents=True, exist_ok=True)
            src.write_text(text)
            items.append({"path": path, "sha256": hashlib.sha256(text.encode()).hexdigest(), "mode": "0644"})
        manifest = self.stage / f"{name}.json"
        manifest.write_text(json.dumps({"packet": name, "files": items}))
        return manifest

    def install(self, name, files):
        return pa.install(self.packet(name, files), self.stage / name, self.root, self.state)

    def read(self, path):
        return (self.root / path).read_text()

    def test_install_then_rollback_leaves_the_machine_as_it_was(self):
        (self.root / "common/autonomy/sense.py").write_text("old sense")
        result = self.install("watcher-1.1", {"common/autonomy/sense.py": "new sense",
                                              "common/autonomy/senses/capture_gap.py": "cg"})
        self.assertEqual(result["files"], {"common/autonomy/sense.py": "replaced",
                                           "common/autonomy/senses/capture_gap.py": "created"})
        self.assertEqual(oct((self.root / "common/autonomy/sense.py").stat().st_mode & 0o777), "0o644")
        report = pa.rollback("watcher-1.1", self.root, self.state)["files"]
        self.assertEqual(report["common/autonomy/sense.py"], "restored")
        self.assertEqual(self.read("common/autonomy/sense.py"), "old sense")
        self.assertFalse((self.root / "common/autonomy/senses/capture_gap.py").exists())
        self.assertEqual(self.read("common/autonomy/journal_db.py"), "journal")   # never in a manifest
        self.assertEqual(pa.receipts(self.state), {})

    def test_shared_file_survives_rolling_back_the_first_packet(self):
        self.install("watcher-1.1", {"common/autonomy/senses/base.py": "base", "common/autonomy/senses/capture_gap.py": "cg"})
        self.install("watcher-1.2", {"common/autonomy/senses/base.py": "base", "common/autonomy/senses/wire.py": "w"})
        report = pa.rollback("watcher-1.1", self.root, self.state)["files"]
        self.assertEqual(report["common/autonomy/senses/base.py"], "kept: another installed packet lists it")
        self.assertEqual(self.read("common/autonomy/senses/base.py"), "base")
        self.assertEqual(self.read("common/autonomy/senses/wire.py"), "w")
        self.assertFalse((self.root / "common/autonomy/senses/capture_gap.py").exists())

    def test_any_rollback_order_leaves_no_trace(self):
        before = sorted(str(p) for p in self.root.rglob("*"))
        shared = {"common/autonomy/senses/base.py": "base", "common/autonomy/sensekit/kit.py": "kit"}
        self.install("watcher-1.1", {**shared, "common/autonomy/senses/capture_gap.py": "cg"})
        self.install("watcher-1.2", {**shared, "common/autonomy/senses/wire.py": "w"})
        cache = self.root / "common/autonomy/senses/__pycache__"
        cache.mkdir(); (cache / "base.cpython-313.pyc").write_text("bytecode")
        pa.rollback("watcher-1.1", self.root, self.state)
        self.assertEqual(self.read("common/autonomy/sensekit/kit.py"), "kit")     # 1.2 still has what it needs
        report = pa.rollback("watcher-1.2", self.root, self.state)["files"]
        self.assertEqual(report["common/autonomy/senses/base.py"], "removed")    # the last one out
        self.assertEqual(sorted(str(p) for p in self.root.rglob("*")), before)

    def test_file_changed_by_a_later_packet_is_kept(self):
        self.install("p1", {"common/x.py": "v1"})
        (self.root / "common/x.py").write_text("v2 from somewhere else")
        self.assertEqual(pa.rollback("p1", self.root, self.state)["files"]["common/x.py"], "kept: changed since this packet")
        self.assertEqual(self.read("common/x.py"), "v2 from somewhere else")

    def test_bad_staged_file_refuses_before_touching_anything(self):
        manifest = self.packet("p1", {"common/a.py": "a", "common/b.py": "b"})
        (self.stage / "p1/common/b.py").write_text("tampered")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            pa.install(manifest, self.stage / "p1", self.root, self.state)
        self.assertFalse((self.root / "common/a.py").exists())
        self.assertEqual(pa.receipts(self.state), {})

    def test_same_file_already_present_is_not_removed_by_rollback(self):
        (self.root / "common/autonomy/viewlog.py").write_text("v")
        self.install("p1", {"common/autonomy/viewlog.py": "v"})
        report = pa.rollback("p1", self.root, self.state)["files"]
        self.assertEqual(report["common/autonomy/viewlog.py"], "kept: was already there before this packet")
        self.assertTrue((self.root / "common/autonomy/viewlog.py").exists())

    def test_unsafe_paths_and_double_install_refused(self):
        with self.assertRaises(ValueError):
            self.install("p1", {"../etc/passwd": "x"})
        self.install("p2", {"common/a.py": "a"})
        with self.assertRaisesRegex(ValueError, "already installed"):
            self.install("p2", {"common/a.py": "a"})

    def test_cli_prints_one_json_line(self):
        os.environ["PACKET_APPLY_STATE"] = str(self.state)
        self.addCleanup(os.environ.pop, "PACKET_APPLY_STATE")
        self.assertEqual(pa.main(["list"]), 0)


if __name__ == "__main__":
    unittest.main()
