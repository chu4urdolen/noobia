"""Which backups count as complete, with and without the book."""
import io
import json
from pathlib import Path
import sqlite3
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import argus_backup as backup  # noqa: E402

import argus_backup_source as source  # noqa: E402

EVENT = (json.dumps({"schema_version": 1, "event_id": "a", "event_date": "2026-08-23", "recorded_at": "2026-08-23T17:00:00Z",
                     "type": "milestone", "title": "T", "summary": "S", "participants": ["Argus"]}) + "\n").encode()


class Backup(unittest.TestCase):
    def folder(self, names, broken=None):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        root, files = Path(box.name), {}
        for name in names:
            path = root / backup.FILES[name]
            if name in ("archive", "station"):
                members = backup.STATION_MEMBERS if name == "station" else {"archive/events/2026/2026.jsonl"}
                with tarfile.open(path, "w") as tar:
                    for member in members:
                        info = tarfile.TarInfo(member)
                        data = EVENT if name == "archive" else b"\n"
                        info.size = len(data)
                        tar.addfile(info, io.BytesIO(data))
            elif name == broken:
                path.write_bytes(b"SQLite format 3\x00" + b"broken" * 200)
            else:
                with sqlite3.connect(path) as db:
                    db.execute("CREATE TABLE t(x)")
                db.close()
            files[path.name] = {"sha256": backup.digest(path)}
        (root / "manifest.json").write_text(json.dumps({"files": files}))
        return root

    def test_old_and_new_backups_are_valid(self):
        base = ["history", "jobs", "archive"]
        for names in (base, base + ["station"], base + ["station", "book"], list(backup.FILES)):
            checked = backup.check_snapshot(self.folder(names))["sqlite_integrity"]
            self.assertEqual(set(checked), set(names) - {"archive", "station"})       # every database is checked

    def test_nexus_asks_only_for_what_the_pi_can_send(self):
        self.assertEqual(set(backup.FILES), set(source.SOURCES) | {"archive", "station"})

    def test_missing_parts_and_a_damaged_book_are_refused(self):
        with self.assertRaises(ValueError):
            backup.check_snapshot(self.folder(["history", "jobs", "archive", "book"]))
        with self.assertRaises((ValueError, sqlite3.DatabaseError)):
            backup.check_snapshot(self.folder(["history", "jobs", "archive", "station", "book"], broken="book"))
        with self.assertRaises((ValueError, sqlite3.DatabaseError)):
            backup.check_snapshot(self.folder(list(backup.FILES), broken="wishes"))
        with self.assertRaises(ValueError):
            backup.check_snapshot(self.folder([n for n in backup.FILES if n != "poems"]))

    def test_a_linked_station_file_is_backed_up_by_content(self):     # blocked every backup from 2026-12-12 to 12-18
        with tempfile.TemporaryDirectory() as box:
            real, link, out = Path(box) / "pushed.md", Path(box) / "AGENTS.md", io.BytesIO()
            real.write_text("shared words")
            link.symlink_to(real)
            with mock.patch.object(source, "STATION_FILES", {"station/AGENTS-common.md": link}), \
                    mock.patch.object(source.sys, "stdout", mock.Mock(buffer=out)):
                source.stream_station()
            out.seek(0)
            with tarfile.open(fileobj=out) as tar:
                self.assertEqual(tar.extractfile("station/AGENTS-common.md").read(), b"shared words")


if __name__ == "__main__":
    unittest.main()
