"""Offline tests for the inference token & Ada-time ledger."""

from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import usage_ledger as u  # noqa: E402


class Tokens(unittest.TestCase):
    def test_responses_api(self):
        body = b'{"id":"r","output":[],"usage":{"input_tokens":8123,"output_tokens":412,"total_tokens":8535}}'
        self.assertEqual(u.tokens(body), (8123, 412))

    def test_streamed_responses_last_event_wins(self):
        sse = (b'event: response.created\ndata: {"usage":{"input_tokens":0,"output_tokens":0}}\n\n'
               b'event: response.completed\ndata: {"response":{"usage":{"input_tokens":900,"output_tokens":55}}}\n\n')
        self.assertEqual(u.tokens(sse), (900, 55))

    def test_chat_completions_and_ollama_native(self):
        self.assertEqual(u.tokens(b'{"usage":{"prompt_tokens":10,"completion_tokens":3}}'), (10, 3))
        self.assertEqual(u.tokens(b'{"done":true,"prompt_eval_count":77,"eval_count":9}'), (77, 9))

    def test_no_usage(self):
        self.assertIsNone(u.tokens(b'{"error":"Ollama unavailable"}'))


class Ledger(unittest.TestCase):
    def test_record_and_summary_with_seconds_and_by_kind(self):
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / "usage.sqlite3"
            # Lynx across two IPs merges into one Noob row
            u.record("192.168.100.107", "/v1/responses", "qwen3.8:27b", 200,
                     b'{"usage":{"input_tokens":8000,"output_tokens":400}}', 12.3, db=db, kind="lan")
            u.record("10.77.241.2", "/v1/responses", "qwen3.8:27b", 500, b"", 30.0, db=db, kind="lan")
            # Dushich across two kinds of work
            u.record("Dushich", "/v1/responses", "qwen3.8:27b", 200,
                     b'{"usage":{"input_tokens":20000,"output_tokens":1200}}', 45.5, db=db, kind="ask:aria")
            u.record("Dushich", "/api/chat", "qwen3.8:27b", 200,
                     b'{"done":true,"prompt_eval_count":5000,"eval_count":300}', 10.0, db=db, kind="solo")

            rows = u.summary(1, db=db)
            self.assertEqual(len(rows), 2)
            # Sorted by seconds descending: Dushich (55.5s) before Lynx (42.3s)
            self.assertEqual(rows[0]["client"], "Dushich")
            self.assertEqual((rows[0]["seconds"], rows[0]["output_tokens"], rows[0]["calls"]), (55.5, 1500, 2))
            self.assertEqual(rows[1]["client"], "Lynx")
            self.assertEqual((rows[1]["seconds"], rows[1]["output_tokens"], rows[1]["uncounted_calls"]), (42.3, 400, 1))

            by_kind = u.summary(1, by_kind=True, db=db)
            self.assertEqual([(r["client"], r["kind"], r["seconds"]) for r in by_kind], [
                ("Dushich", "ask:aria", 45.5),
                ("Lynx", "lan", 42.3),
                ("Dushich", "solo", 10.0),
            ])

    def test_old_database_without_kind_column_is_read_without_mutating_schema(self):
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / "usage.sqlite3"
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE usage (t REAL, client TEXT, path TEXT, model TEXT,"
                         " status INTEGER, tin INTEGER, tout INTEGER, seconds REAL)")
            import time
            conn.execute("INSERT INTO usage VALUES (?,?,?,?,?,?,?,?)",
                         (time.time(), "192.168.100.154", "/v1/responses", "qwen3.8:27b", 200, 5000, 250, 9.5))
            conn.commit()
            conn.close()

            rows = u.summary(1, by_kind=True, db=db)
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]["client"], rows[0]["kind"], rows[0]["seconds"], rows[0]["output_tokens"]),
                             ("Iris", "lan", 9.5, 250))

            # summary() must NOT have altered the old table's schema
            conn = sqlite3.connect(db)
            cols_after_read = {r[1] for r in conn.execute("PRAGMA table_info(usage)").fetchall()}
            conn.close()
            self.assertNotIn("kind", cols_after_read)

            # record() migrates cleanly when writing
            u.record("Dushich", "/api/chat", "qwen3.8:27b", 200, b'{"prompt_eval_count":10,"eval_count":5}', 1.2, db=db, kind="solo")
            conn = sqlite3.connect(db)
            cols_after_write = {r[1] for r in conn.execute("PRAGMA table_info(usage)").fetchall()}
            conn.close()
            self.assertIn("kind", cols_after_write)

    def test_map_local_attribution(self):
        self.assertEqual(u.map_local_attribution("dushich", "solo"), ("Dushich", "solo"))
        self.assertEqual(u.map_local_attribution("aria", "ask"), ("Dushich", "ask:aria"))
        self.assertEqual(u.map_local_attribution("banshee", "mirror"), ("Dushich", "mirror:banshee"))
        self.assertEqual(u.map_local_attribution("aigel", "aigel"), ("Aigel", "aigel"))
        self.assertEqual(u.map_local_attribution("", ""), ("Dushich", "local"))

    def test_record_never_raises(self):
        u.record("x", "/v1/responses", "m", 200, b"", 1.0, db=Path("/proc/nope/usage.sqlite3"))


if __name__ == "__main__":
    unittest.main()
