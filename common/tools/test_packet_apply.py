"""packet-apply: install with a receipt; rollback restores, removes only what it created, keeps shared files."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import io
import unittest
from unittest import mock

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
            os.chmod(src, 0o644)
            items.append({"path": path, "sha256": hashlib.sha256(text.encode()).hexdigest(), "mode": "0644"})
        manifest = self.stage / f"{name}.json"
        manifest.write_text(json.dumps({"packet": name, "files": items}))
        return manifest

    def install(self, name, files):
        return pa.install(self.packet(name, files).read_bytes(), self.stage / name, self.root, self.state,
                          allow_unpinned=True)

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
            pa.install(manifest.read_bytes(), self.stage / "p1", self.root, self.state, allow_unpinned=True)
        self.assertFalse((self.root / "common/a.py").exists())
        self.assertEqual(pa.receipts(self.state), {})

    def test_same_file_already_present_is_not_removed_by_rollback(self):
        (self.root / "common/autonomy/viewlog.py").write_text("v")
        os.chmod(self.root / "common/autonomy/viewlog.py", 0o644)
        self.install("p1", {"common/autonomy/viewlog.py": "v"})
        report = pa.rollback("p1", self.root, self.state)["files"]
        self.assertEqual(report["common/autonomy/viewlog.py"], "kept: was already there before this packet")
        self.assertTrue((self.root / "common/autonomy/viewlog.py").exists())

    def test_unsafe_paths_and_double_install_refused(self):
        with self.assertRaises(ValueError):
            self.install("p1", {"../etc/passwd": "x"})
        self.install("p2", {"common/a.py": "a"})
        with self.assertRaisesRegex(ValueError, "receipt already"):
            self.install("p2", {"common/a.py": "a"})

    def test_staged_mode_must_match(self):
        manifest = self.packet("p1", {"common/a.py": "a"})
        os.chmod(self.stage / "p1/common/a.py", 0o600)
        with self.assertRaisesRegex(ValueError, "mode 0600 is not 0644"):
            pa.install(manifest.read_bytes(), self.stage / "p1", self.root, self.state, allow_unpinned=True)

    def test_existing_identical_file_gets_its_old_mode_back(self):
        f = self.root / "common/autonomy/viewlog.py"
        f.write_text("v"); os.chmod(f, 0o600)
        self.install("p1", {"common/autonomy/viewlog.py": "v"})
        self.assertEqual(pa.mode_of(f), "0644")
        report = pa.rollback("p1", self.root, self.state)["files"]
        self.assertEqual(report["common/autonomy/viewlog.py"], "kept: was already there; its mode restored")
        self.assertEqual(pa.mode_of(f), "0600")

    def test_install_cut_off_half_way_can_be_rolled_back(self):
        (self.root / "common/b.py").write_text("old b")
        manifest = self.packet("p1", {"common/new/a.py": "a", "common/b.py": "new b", "common/c.py": "c"})
        real, calls = pa.shutil.copyfile, []

        def failing(src, dst, *a, **k):
            calls.append(dst)
            if len(calls) == 3:                      # a.py, b.py's backup, then b.py's new copy fails
                raise OSError("disk full")
            return real(src, dst, *a, **k)
        with mock.patch.object(pa.shutil, "copyfile", failing):
            with self.assertRaises(OSError):
                pa.install(manifest.read_bytes(), self.stage / "p1", self.root, self.state, allow_unpinned=True)
        self.assertEqual(pa.receipts(self.state)["p1"]["status"], "installing")
        with self.assertRaisesRegex(ValueError, "cut off"):
            pa.install(manifest.read_bytes(), self.stage / "p1", self.root, self.state, allow_unpinned=True)
        report = pa.rollback("p1", self.root, self.state)["files"]
        self.assertEqual(report["common/new/a.py"], "removed")
        self.assertEqual(report["common/b.py"], "kept: still the old file (install was cut off before it)")
        self.assertEqual(self.read("common/b.py"), "old b")
        self.assertFalse((self.root / "common/new").exists())
        self.assertFalse((self.root / "common/c.py").exists())

    def test_manifest_must_match_the_pinned_stage_folder(self):
        manifest = self.packet("p1", {"common/a.py": "a"}).read_bytes()
        digest = hashlib.sha256(manifest).hexdigest()
        pinned = self.stage / f"p1-{digest[:12]}"
        (self.stage / "p1").rename(pinned)
        self.assertTrue(pa.install(manifest, pinned, self.root, self.state)["ok"])
        wrong = self.stage / "p2-000000000000"
        (wrong / "common").mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "does not match"):
            pa.install(manifest.replace(b'"p1"', b'"p2"'), wrong, self.root, self.state)

    def test_unpinned_stage_refused_unless_allowed(self):
        manifest = self.packet("p1", {"common/a.py": "a"}).read_bytes()
        with self.assertRaisesRegex(ValueError, "not a pinned stage folder"):
            pa.install(manifest, self.stage / "p1", self.root, self.state)
        self.assertEqual(pa.receipts(self.state), {})

    def test_rollback_clears_half_written_copies(self):
        self.install("p1", {"common/a.py": "a"})
        stray = self.root / "common/.a.py.packet-new"
        stray.write_text("half")
        pa.rollback("p1", self.root, self.state)
        self.assertFalse(stray.exists())

    def test_protected_folders_are_refused_whole(self):
        manifest = self.packet("p1", {"common/a.py": "a", "argus/data/x": "x"}).read_bytes()
        with self.assertRaisesRegex(ValueError, "inside protected"):
            pa.install(manifest, self.stage / "p1", self.root, self.state, allow_unpinned=True,
                       protect=[self.root / "argus/data"])
        self.assertFalse((self.root / "common/a.py").exists())          # nothing at all was installed
        self.assertEqual(pa.receipts(self.state), {})

    def test_protected_folder_reached_through_a_symlink(self):
        (self.root / "argus/data").mkdir(parents=True)
        (self.root / "common/sneaky").symlink_to(self.root / "argus/data")
        manifest = self.packet("p1", {"common/sneaky/history.sqlite3": "x"}).read_bytes()
        with self.assertRaisesRegex(ValueError, "inside protected"):
            pa.install(manifest, self.stage / "p1", self.root, self.state, allow_unpinned=True,
                       protect=[self.root / "argus/data"])

    def test_private_folder_is_refused_without_any_flag(self):
        # Wish 8: the private guard is built in, not a flag someone must remember.
        (self.root / "argus/private").mkdir(parents=True)
        (self.root / "argus/private/journal.sqlite3").write_text("private words")
        manifest = self.packet("p1", {"common/a.py": "a", "argus/private/stolen.py": "x"}).read_bytes()
        with self.assertRaisesRegex(ValueError, "private folder"):
            pa.install(manifest, self.stage / "p1", self.root, self.state, allow_unpinned=True)
        self.assertFalse((self.root / "common/a.py").exists())          # the whole packet is refused
        self.assertEqual((self.root / "argus/private/journal.sqlite3").read_text(), "private words")
        self.assertEqual(pa.receipts(self.state), {})

    def test_private_folder_reached_through_a_symlink_is_refused(self):
        # the stated wish: a link into a private folder is refused, even though the path looks innocent
        (self.root / "argus/private").mkdir(parents=True)
        (self.root / "argus/private/journal.sqlite3").write_text("private words")
        (self.root / "common/sneaky").symlink_to(self.root / "argus/private")
        manifest = self.packet("p1", {"common/sneaky/stolen.py": "x"}).read_bytes()
        with self.assertRaisesRegex(ValueError, "private folder"):
            pa.install(manifest, self.stage / "p1", self.root, self.state, allow_unpinned=True)
        self.assertEqual(sorted(p.name for p in (self.root / "argus/private").iterdir()), ["journal.sqlite3"])
        self.assertEqual(pa.receipts(self.state), {})

    def test_private_folder_outside_root_reached_through_a_symlink_is_refused(self):
        outside = self.state.parent / "elsewhere"
        (outside / "private").mkdir(parents=True)
        (outside / "private/journal.sqlite3").write_text("private words")
        (self.root / "esc").symlink_to(outside / "private")
        manifest = self.packet("p1", {"esc/stolen.py": "x"}).read_bytes()
        with self.assertRaisesRegex(ValueError, "private folder"):
            pa.install(manifest, self.stage / "p1", self.root, self.state, allow_unpinned=True)
        self.assertEqual(sorted(p.name for p in (outside / "private").iterdir()), ["journal.sqlite3"])
        self.assertEqual(pa.receipts(self.state), {})

    def test_state_folder_is_required(self):
        os.environ.pop("PACKET_APPLY_STATE", None)
        with self.assertRaisesRegex(ValueError, "give --state"):
            pa.state_dir(None)

    def test_cli_with_manifest_on_stdin(self):
        manifest = self.packet("p1", {"common/a.py": "a"})
        with mock.patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(manifest.read_bytes()))), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            code = pa.main(["--state", str(self.state), "install", "-", "--from", str(self.stage / "p1"),
                            "--root", str(self.root), "--allow-unpinned"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["files"], {"common/a.py": "created"})


if __name__ == "__main__":
    unittest.main()
