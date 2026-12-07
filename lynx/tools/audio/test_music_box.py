#!/usr/bin/env python3
"""Offline unit & integration tests for Lynx's music_box.py drop-in tool.

Tests compact paged listing at 144 and 1,000 songs (< 16,384 byte tool limit),
search & sort, forgiving replay (exact match wins over case-insensitive,
ambiguous case refusal, typo suggestions), surprise old-song replay, and zero
mutation/loss of existing songs.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest

SCRIPT_PATH = Path(__file__).resolve().parent / "music_box.py"
TOOL_OUTPUT_LIMIT = 16384


class _DummyMixerServer:
    """Minimal Unix stream socket server that accepts and drains PCM frames."""

    def __init__(self, sock_path: Path) -> None:
        self.sock_path = sock_path
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(str(sock_path))
        self._sock.listen(16)
        self._sock.settimeout(0.1)
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._drain, args=(conn,), daemon=True).start()

    @staticmethod
    def _drain(conn: socket.socket) -> None:
        try:
            conn.settimeout(2.0)
            while conn.recv(65536):
                pass
        except OSError:
            pass
        finally:
            conn.close()

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        try:
            self._sock.close()
        except OSError:
            pass
        self._thread.join(timeout=1.0)


def _seed_db(db_path: Path, rows: list[tuple[str, float, str, str, float, float, int]]) -> None:
    con = sqlite3.connect(str(db_path))
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS songs (
            name TEXT PRIMARY KEY,
            period REAL NOT NULL,
            instrument TEXT NOT NULL,
            pattern TEXT NOT NULL,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            play_count INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    con.executemany(
        "INSERT INTO songs (name, period, instrument, pattern, created_at, updated_at, play_count) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    con.commit()
    con.close()


def _snapshot_immutable_fields(db_path: Path) -> list[tuple[str, float, str, str, float]]:
    con = sqlite3.connect(str(db_path))
    rows = con.execute(
        "SELECT name, period, instrument, pattern, created_at FROM songs ORDER BY name ASC"
    ).fetchall()
    con.close()
    return rows


def _run_tool(payload: dict, db_path: Path, sock_path: Path) -> tuple[subprocess.CompletedProcess, dict]:
    env = os.environ.copy()
    env["LYNX_MUSIC_DB"] = str(db_path)
    env["LYNX_MIXER_SOCK"] = str(sock_path)
    proc = subprocess.run(
        [sys.executable, str(SCRIPT_PATH)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        env=env,
        timeout=15,
        check=False,
    )
    data = json.loads(proc.stdout)
    return proc, data


class TestMusicBoxTool(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self.tmp.name)
        self.db_path = self.tmp_dir / "music_box.db"
        self.sock_path = self.tmp_dir / "mixer.sock"
        self.mixer = _DummyMixerServer(self.sock_path)
        self.mixer.start()

    def tearDown(self) -> None:
        self.mixer.stop()
        self.tmp.cleanup()

    def test_noobia_tool_header_valid_and_mentions_replay(self) -> None:
        lines = SCRIPT_PATH.read_text(encoding="utf-8").splitlines()
        self.assertTrue(lines[1].startswith("# NOOBIA_TOOL:"))
        meta = json.loads(lines[1].split("# NOOBIA_TOOL:", 1)[1].strip())
        desc = meta["description"].lower()
        self.assertIn("replay", desc)
        self.assertIn("saved", desc)
        self.assertIn("surprise", desc)
        params = meta["parameters"]
        self.assertFalse(params["additionalProperties"])
        props = params["properties"]
        for key in ("name", "action", "query", "limit", "offset", "sort", "period", "instrument", "pattern"):
            self.assertIn(key, props)
        self.assertIn("replay", props["action"]["enum"])
        self.assertIn("surprise", props["action"]["enum"])
        self.assertIn("list", props["action"]["enum"])

    def test_list_144_songs_compact_and_paged(self) -> None:
        # 144 songs with ~140-char patterns (~22 KB if patterns were included)
        long_pat = " ".join(str(i % 13) for i in range(60))
        rows = [
            (f"Melody {i:03d}", 0.05, "chime", long_pat, 1000.0 + i, 1000.0 + i, 1 if i < 140 else 3)
            for i in range(144)
        ]
        _seed_db(self.db_path, rows)

        proc, data = _run_tool({"action": "list"}, self.db_path, self.sock_path)
        self.assertEqual(proc.returncode, 0)
        self.assertLess(len(proc.stdout.encode("utf-8")), TOOL_OUTPUT_LIMIT)
        self.assertTrue(data["ok"])
        self.assertEqual(data["total"], 144)
        self.assertEqual(data["matched"], 144)
        self.assertEqual(data["count"], 50)
        self.assertTrue(data["has_more"])
        self.assertEqual(data["next_offset"], 50)
        for s in data["songs"]:
            self.assertNotIn("pattern", s)
            self.assertEqual(set(s.keys()), {"name", "instrument", "steps", "duration_s", "play_count"})
            self.assertEqual(s["steps"], 60)

        # Page through all 144 songs cleanly
        seen: list[str] = []
        offset = 0
        while True:
            p, page = _run_tool({"action": "list", "offset": offset, "limit": 50}, self.db_path, self.sock_path)
            self.assertLess(len(p.stdout.encode("utf-8")), TOOL_OUTPUT_LIMIT)
            seen.extend(s["name"] for s in page["songs"])
            if not page["has_more"]:
                break
            offset = page["next_offset"]
        self.assertEqual(len(seen), 144)
        self.assertEqual(len(set(seen)), 144)

    def test_list_1000_songs_long_names_under_byte_limit_and_searchable(self) -> None:
        long_pat = "0 4 7 12 . 7 4 0 " * 8
        rows = []
        for i in range(1000):
            tag = "starlight_chime" if i % 100 == 0 else "night_drift"
            name = f"{tag}_{i:04d}_" + ("x" * 40)  # ~60-char names
            rows.append((name, 0.05, "bell", long_pat.strip(), 1000.0 + i, 1000.0 + i, i % 5))
        _seed_db(self.db_path, rows)

        # Even with limit=100 and 60-char names, output stays strictly < 16384 bytes
        for lim in (50, 100):
            proc, data = _run_tool({"action": "list", "limit": lim}, self.db_path, self.sock_path)
            self.assertEqual(proc.returncode, 0)
            self.assertLess(len(proc.stdout.encode("utf-8")), TOOL_OUTPUT_LIMIT)
            self.assertTrue(data["ok"])
            self.assertEqual(data["total"], 1000)
            self.assertTrue(data["has_more"])
            self.assertGreater(data["count"], 0)

        # Case-insensitive substring search with literal underscore
        proc, data = _run_tool({"action": "list", "query": "STARLIGHT_CHIME"}, self.db_path, self.sock_path)
        self.assertLess(len(proc.stdout.encode("utf-8")), TOOL_OUTPUT_LIMIT)
        self.assertEqual(data["total"], 1000)
        self.assertEqual(data["matched"], 10)
        self.assertEqual(data["count"], 10)
        self.assertFalse(data["has_more"])

        # Sort orders work cleanly
        for sort_mode in ("recent", "oldest", "least_played", "most_played", "name"):
            _, sdata = _run_tool({"action": "list", "sort": sort_mode, "limit": 10}, self.db_path, self.sock_path)
            self.assertTrue(sdata["ok"])
            self.assertEqual(sdata["sort"], sort_mode)
            self.assertEqual(sdata["count"], 10)

    def test_forgiving_replay_exact_wins_case_insensitive_ambiguous_and_suggestions(self) -> None:
        rows = [
            ("Drifters", 0.05, "chime", "0 4 7", 100.0, 100.0, 1),
            ("drifters", 0.05, "bell", "-12 -8 -5 0", 101.0, 101.0, 2),
            ("Sunrise", 0.05, "pluck", "0 2 4 7 12", 102.0, 102.0, 1),
            ("Moonbeam", 0.05, "sine", "12 7 4 0", 103.0, 103.0, 0),
        ]
        _seed_db(self.db_path, rows)
        before = _snapshot_immutable_fields(self.db_path)

        # 1. Exact match 'Drifters' wins over 'drifters'
        _, d1 = _run_tool({"name": "Drifters"}, self.db_path, self.sock_path)
        self.assertTrue(d1["ok"])
        self.assertEqual(d1["name"], "Drifters")
        self.assertEqual(d1["instrument"], "chime")
        self.assertEqual(d1["steps"], 3)
        self.assertEqual(d1["play_count"], 2)
        self.assertTrue(d1["replayed"])

        # 2. Exact match 'drifters' wins over 'Drifters'
        _, d2 = _run_tool({"action": "replay", "name": "drifters"}, self.db_path, self.sock_path)
        self.assertTrue(d2["ok"])
        self.assertEqual(d2["name"], "drifters")
        self.assertEqual(d2["instrument"], "bell")
        self.assertEqual(d2["steps"], 4)
        self.assertEqual(d2["play_count"], 3)
        self.assertTrue(d2["replayed"])

        # 3. Ambiguous case 'DRIFTERS' refuses to guess and lists both
        _, d3 = _run_tool({"name": "DRIFTERS"}, self.db_path, self.sock_path)
        self.assertFalse(d3["ok"])
        self.assertTrue(d3["ambiguous"])
        self.assertEqual(d3["matches"], ["Drifters", "drifters"])

        # 4. Unique case-insensitive match 'sunrise' replays 'Sunrise'
        _, d4 = _run_tool({"name": "sunrise"}, self.db_path, self.sock_path)
        self.assertTrue(d4["ok"])
        self.assertEqual(d4["name"], "Sunrise")
        self.assertEqual(d4["matched_by"], "case_insensitive")
        self.assertEqual(d4["requested_name"], "sunrise")
        self.assertEqual(d4["play_count"], 2)

        # 5. Typo 'Driftrs' returns close suggestions including Drifters/drifters
        _, d5 = _run_tool({"name": "Driftrs"}, self.db_path, self.sock_path)
        self.assertFalse(d5["ok"])
        self.assertIn("suggestions", d5)
        self.assertIn("Drifters", d5["suggestions"])

        # 6. Zero songs changed, renamed, or lost
        self.assertEqual(_snapshot_immutable_fields(self.db_path), before)

    def test_surprise_old_song_and_exact_name_precedence(self) -> None:
        rows = [
            ("Old Unplayed A", 0.05, "chime", "0 4 7", 10.0, 10.0, 0),
            ("Old Unplayed B", 0.05, "bell", "0 7 12", 11.0, 11.0, 0),
            ("Recent Favorite", 0.05, "pluck", "0 2 4", 9999.0, 9999.0, 50),
        ]
        # Add 20 more played songs so the top-12 least-played pool excludes Recent Favorite
        for i in range(20):
            rows.append((f"Mid Song {i:02d}", 0.05, "sine", "0 4", 500.0 + i, 500.0 + i, 3))
        _seed_db(self.db_path, rows)

        _, s1 = _run_tool({"action": "surprise"}, self.db_path, self.sock_path)
        self.assertTrue(s1["ok"])
        self.assertTrue(s1["surprise"])
        self.assertTrue(s1["replayed"])
        self.assertNotEqual(s1["name"], "Recent Favorite")
        self.assertGreaterEqual(s1["play_count"], 1)

        _, s2 = _run_tool({"name": "surprise"}, self.db_path, self.sock_path)
        self.assertTrue(s2["ok"])
        self.assertTrue(s2["surprise"])

        # If a song literally named 'surprise' exists, exact match wins!
        con = sqlite3.connect(str(self.db_path))
        con.execute(
            "INSERT INTO songs (name, period, instrument, pattern, created_at, updated_at, play_count) "
            "VALUES ('surprise', 0.05, 'pluck', '12 12 12', 2000.0, 2000.0, 10)"
        )
        con.commit()
        con.close()
        _, s3 = _run_tool({"name": "surprise"}, self.db_path, self.sock_path)
        self.assertTrue(s3["ok"])
        self.assertEqual(s3["name"], "surprise")
        self.assertNotIn("surprise", s3)
        self.assertEqual(s3["play_count"], 11)


if __name__ == "__main__":
    unittest.main()
