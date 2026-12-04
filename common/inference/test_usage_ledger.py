"""Offline tests for the inference token ledger."""

from pathlib import Path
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
    def test_record_and_summary(self):
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / "usage.sqlite3"
            u.record("192.168.100.107", "/v1/responses", "qwen3.8:27b", 200,
                     b'{"usage":{"input_tokens":8000,"output_tokens":400}}', 12.3, db=db)
            u.record("192.168.100.107", "/v1/responses", "qwen3.8:27b", 500, b"", 300.0, db=db)
            rows = u.summary(1, db=db)
            self.assertEqual(len(rows), 1)
            r = rows[0]
            self.assertEqual((r["client"], r["calls"], r["input_tokens"], r["output_tokens"], r["uncounted_calls"]),
                             ("Lynx", 2, 8000, 400, 1))

    def test_record_never_raises(self):
        u.record("x", "/v1/responses", "m", 200, b"", 1.0, db=Path("/proc/nope/usage.sqlite3"))


if __name__ == "__main__":
    unittest.main()
