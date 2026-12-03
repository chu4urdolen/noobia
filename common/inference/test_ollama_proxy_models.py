"""Which model each proxy request may use (resolve_model); offline."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("ollama_proxy", Path(__file__).with_name("ollama-proxy.py"))
proxy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(proxy)


class ResolveModel(unittest.TestCase):
    def test_chat_models_unchanged(self):
        for m in ("qwen3.8-27b", "qwen3.8:27b", "gpt-oss-20b"):
            for path in ("/v1/chat/completions", "/v1/responses", "/v1/embeddings"):
                self.assertEqual(proxy.resolve_model(path, m), "qwen3.8:27b")

    def test_embedding_model_only_for_embeddings(self):
        self.assertEqual(proxy.resolve_model("/v1/embeddings", "qwen3-embedding:0.6b"), "qwen3-embedding:0.6b")
        self.assertIsNone(proxy.resolve_model("/v1/chat/completions", "qwen3-embedding:0.6b"))
        self.assertIsNone(proxy.resolve_model("/v1/responses", "qwen3-embedding:0.6b"))

    def test_anything_else_refused(self):
        for m in (None, "", "llama3:70b", "gpt-5", ["qwen3.8:27b"]):
            self.assertIsNone(proxy.resolve_model("/v1/embeddings", m))


if __name__ == "__main__":
    unittest.main()
