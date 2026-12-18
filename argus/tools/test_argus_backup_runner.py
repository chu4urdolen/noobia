#!/usr/bin/env python3
"""Unit tests for argus/tools/argus_backup_runner.py (#1728)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import argus_backup_runner as runner


class ArgusBackupRunnerTest(unittest.TestCase):
    def test_retention_keeps_14_daily_plus_12_accumulating_monthly(self):
        # 14 daily in Dec 2026 + 2 snapshots per month for 14 earlier months (2025-10..2026-11)
        snaps = [f"202612{d:02d}T120000Z" for d in range(5, 19)]  # 14 daily
        months = [
            "202611", "202610", "202609", "202608", "202607", "202606",
            "202605", "202604", "202603", "202602", "202601", "202512",
            "202511", "202510",
        ]
        for ym in months:
            snaps.append(f"{ym}05T120000Z")
            snaps.append(f"{ym}25T120000Z")
        snaps.append(".incomplete-ignore")

        keep, prune = runner.compute_retention(snaps, keep_daily=14, keep_monthly=12)
        self.assertEqual(len(keep), 26)  # 14 daily + 12 monthly
        # Newest snapshot of each of the 12 most recent prior months kept
        for ym in months[:12]:
            self.assertIn(f"{ym}25T120000Z", keep)
            self.assertIn(f"{ym}05T120000Z", prune)
        # 13th and 14th months pruned
        self.assertIn("20251125T120000Z", prune)
        self.assertIn("20251025T120000Z", prune)
        # Low-disk fallback trims monthlies to 6 before cutting any daily
        keep_tight, _ = runner.compute_retention(snaps, keep_daily=14, keep_monthly=6)
        self.assertEqual(len(keep_tight), 20)
        for d in range(5, 19):
            self.assertIn(f"202612{d:02d}T120000Z", keep_tight)

    def test_classify_severity(self):
        self.assertEqual(runner.classify_severity("ssh: connect to host argus port 22: No route to host"), "TRANSIENT")
        self.assertEqual(runner.classify_severity("argus_backup.py create timed out after 180s"), "TRANSIENT")
        self.assertEqual(runner.classify_severity("argus-backup: backup hash mismatch: book.sqlite3"), "INVESTIGATE")

    def test_alert_lifecycle_open_dedup_and_recover_close(self):
        with tempfile.TemporaryDirectory() as tmp:
            bdir = Path(tmp) / "backups"
            bdir.mkdir()
            sfile = Path(tmp) / "state.json"
            notes: list[str] = []
            closed: list[int] = []
            pings: list[tuple[tuple[str, ...], str]] = []

            def fake_add(msg: str) -> int:
                notes.append(msg)
                return 2000 + len(notes)

            def fake_close(nid: int) -> bool:
                closed.append(nid)
                return True

            def fake_ping(recips, msg):
                pings.append((recips, msg))
                return list(recips)

            t0 = datetime(2026, 12, 18, 19, 0, tzinfo=timezone.utc)
            rc, res = runner.cmd_run(
                backup_dir=bdir, state_file=sfile,
                invoke_fn=lambda a, f: (1, "", "ssh: Connection refused"),
                add_note_fn=fake_add, close_note_fn=fake_close, ping_fn=fake_ping,
                now_fn=lambda: t0,
            )
            self.assertEqual(rc, 1)
            self.assertEqual(res["severity"], "TRANSIENT")
            self.assertEqual(res["alert_note_id"], 2001)
            self.assertEqual(len(notes), 1)
            self.assertEqual(len(pings), 1)

            # Second failure 1h later does not open a duplicate note or spam ping
            rc2, res2 = runner.cmd_run(
                backup_dir=bdir, state_file=sfile,
                invoke_fn=lambda a, f: (1, "", "ssh: Connection refused"),
                add_note_fn=fake_add, close_note_fn=fake_close, ping_fn=fake_ping,
                now_fn=lambda: t0 + timedelta(hours=1),
            )
            self.assertEqual(rc2, 1)
            self.assertEqual(res2["alert_note_id"], 2001)
            self.assertEqual(len(notes), 1)
            self.assertEqual(len(pings), 1)

            # Next run succeeds -> closes alert #2001 and notifies Argus
            snap_dir = bdir / "20261219T190000Z"
            snap_dir.mkdir()
            rc3, res3 = runner.cmd_run(
                backup_dir=bdir, state_file=sfile,
                invoke_fn=lambda a, f: (0, json.dumps({"backup": str(snap_dir)}), ""),
                add_note_fn=fake_add, close_note_fn=fake_close, ping_fn=fake_ping,
                now_fn=lambda: t0 + timedelta(hours=24),
            )
            self.assertEqual(rc3, 0)
            self.assertTrue(res3["ok"])
            self.assertEqual(closed, [2001])
            self.assertNotIn("open_alert", runner.load_state(sfile))

    def test_watchdog_catches_missed_cycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            bdir = Path(tmp) / "backups"
            bdir.mkdir()
            (bdir / "20261216T120000Z").mkdir()
            sfile = Path(tmp) / "state.json"
            notes: list[str] = []
            pings: list[str] = []

            t_fresh = datetime(2026, 12, 17, 10, 0, tzinfo=timezone.utc)
            rc_ok, _ = runner.cmd_watchdog(
                backup_dir=bdir, state_file=sfile, max_age_hours=30.0,
                add_note_fn=lambda m: (notes.append(m), 3001)[1],
                ping_fn=lambda r, m: (pings.append(m), list(r))[1],
                now_fn=lambda: t_fresh,
            )
            self.assertEqual(rc_ok, 0)
            self.assertEqual(notes, [])

            t_stale = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
            rc_bad, res_bad = runner.cmd_watchdog(
                backup_dir=bdir, state_file=sfile, max_age_hours=30.0,
                add_note_fn=lambda m: (notes.append(m), 3001)[1],
                ping_fn=lambda r, m: (pings.append(m), list(r))[1],
                now_fn=lambda: t_stale,
            )
            self.assertEqual(rc_bad, 1)
            self.assertEqual(res_bad["severity"], "MISSED-CYCLE")
            self.assertEqual(len(notes), 1)
            self.assertEqual(len(pings), 1)

    def test_verify_latest_success_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            bdir = Path(tmp) / "backups"
            bdir.mkdir()
            (bdir / "20261218T133804Z").mkdir()
            sfile = Path(tmp) / "state.json"

            rc, res = runner.cmd_verify_latest(
                backup_dir=bdir, state_file=sfile,
                invoke_fn=lambda a, f: (0, json.dumps({"backup": str(f), "sqlite_integrity": {"book": "ok"}}), ""),
            )
            self.assertEqual(rc, 0)
            self.assertEqual(res["snapshot"], "20261218T133804Z")

            notes: list[str] = []
            rc2, res2 = runner.cmd_verify_latest(
                backup_dir=bdir, state_file=sfile,
                invoke_fn=lambda a, f: (1, "", "backup hash mismatch: book.sqlite3"),
                add_note_fn=lambda m: (notes.append(m), 4001)[1],
                ping_fn=lambda r, m: list(r),
            )
            self.assertEqual(rc2, 1)
            self.assertEqual(res2["severity"], "INVESTIGATE")
            self.assertEqual(len(notes), 1)


if __name__ == "__main__":
    unittest.main()
