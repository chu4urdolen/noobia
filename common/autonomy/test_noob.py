"""Tests for the one-config loader (noob.py) with a temporary contact book."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

BOOK = """| Inhabitant | Who and where | Current contact route | Agent instructions | Address | Probe ports |
| --- | --- | --- | --- | --- | --- |
| Lynx | phone | NRP/1 | — | 10.0.0.7 | 2222 |

## Machines

| Machine | Address | Probe ports | What it is |
| --- | --- | --- | --- |
| Nexus | 10.0.0.6 | 22 | workshop |
"""


class NoobTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        (self.root / "book.md").write_text(BOOK)
        os.environ["NOOBIA_CONTACT_BOOK"] = str(self.root / "book.md")
        import contacts, noob
        self.noob = noob

    def tearDown(self):
        os.environ.pop("NOOBIA_CONTACT_BOOK", None)
        self.folder.cleanup()

    def write(self, name, data):
        path = self.root / name
        path.write_text(json.dumps(data))
        return path

    def test_v2_resolves_services_through_the_contact_book(self):
        (self.root / "brain.key").write_text("secret\n")
        cfg = self.write("noob.json", {"version": 2, "name": "lynx", "home": "/data",
                                       "services": {"brain": ["Nexus:8080/v1", "local:11434/v1"], "aigel": "Nexus:112"},
                                       "keys": {"brain": str(self.root / "brain.key")}})
        n = self.noob.Noob.load(cfg)
        self.assertEqual(n.url("brain"), "http://10.0.0.6:8080/v1")
        self.assertEqual(n.urls("brain"), ["http://10.0.0.6:8080/v1", "http://127.0.0.1:11434/v1"])
        self.assertEqual(n.memory_db, Path("/data/memory/memory.db"))
        self.assertEqual(n.key("brain"), "secret")
        self.assertEqual([b["tier"] for b in n.brain_backends()], ["nexus", "local"])
        self.assertEqual(n.brain_backends()[0]["key_path"], str(self.root / "brain.key"))
        self.assertIsNone(n.brain_backends()[1]["key_path"])
        self.assertEqual(n.autonomy_config()["aigel"]["url"], "http://10.0.0.6:112/api/v1/chunk")

    def test_defaults_fill_a_minimal_config(self):
        n = self.noob.Noob.load(self.write("noob.json", {"version": 2, "name": "iris"}))
        self.assertEqual((n.timezone, str(n.home)), ("Europe/Sofia", "/var/lib/noobia"))
        self.assertEqual(n.urls("aigel"), ["http://10.0.0.6:112"])

    def test_unknown_machine_resolves_to_nothing(self):
        n = self.noob.Noob.load(self.write("noob.json", {"version": 2, "name": "x", "services": {"aigel": "Mars:1"}}))
        self.assertIsNone(n.url("aigel"))

    def test_legacy_files_give_the_same_view_and_round_trip_autonomy_json(self):
        autonomy = {"host": "lynx", "view": {"backend": "file", "log_file": "/var/log/lynx/messages"},
                    "aigel": {"url": "http://10.0.0.6:112/api/v1/chunk", "hmac_secret_file": "/etc/s", "enabled": False},
                    "trigger": {"window_s": 120.0}, "harness": {"silence_s": 360.0}, "kill_switch": "/etc/k",
                    "interval_s": 1.0}
        brain = {"default_model": "qwen3.8:27b", "backends": [
            {"name": "nexus-qwen", "tier": "nexus", "base_url": "http://10.0.0.6:8080/v1", "key_path": "/etc/k1"},
            {"name": "local-qwen", "tier": "local", "base_url": "http://127.0.0.1:11434/v1"},
            {"name": "cloud", "tier": "cloud", "base_url": "https://api.openai.com/v1"}]}
        profile = {"name": "lynx", "memory": {"notes_db": "/var/lib/noobia/memory/notes.db"}}
        n = self.noob.Noob.from_legacy(profile, self.write("noob.json", profile), self.write("autonomy.json", autonomy),
                                       self.write("brain.json", brain))
        self.assertEqual(n.config["services"]["brain"], ["Nexus:8080/v1", "local:11434/v1"])
        self.assertEqual(n.config["services"]["aigel"], "Nexus:112")
        self.assertEqual(n.autonomy_config(), autonomy)
        self.assertNotIn("cloud", [b["tier"] for b in n.brain_backends()])
        self.assertIn("cloud", [b["tier"] for b in n.brain_backends(private=False)])

    def test_multi_provider_cloud_brain_chain_and_private_exclusion(self):
        cfg = self.write("noob.json", {
            "version": 2, "name": "lynx", "model": "qwen3.8:27b",
            "services": {
                "brain": ["Nexus:8080/v1"],
                "cloud_brain": [
                    {"name": "openai", "base_url": "https://api.openai.com/v1", "model": "gpt-5.4-mini",
                     "key_path": "/etc/lynx/openai.key", "daily_token_limit": 2400000},
                    {"name": "deepseek", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-flash",
                     "key_path": "/etc/lynx/deepseek.key"},
                ],
            },
            "keys": {"brain": "/etc/lynx/nexus-inference.key"},
        })
        n = self.noob.Noob.load(cfg)
        self.assertEqual([b["tier"] for b in n.brain_backends(private=True)], ["nexus"])
        full = n.brain_backends(private=False)
        self.assertEqual([(b["name"], b["model"], b.get("daily_token_limit")) for b in full], [
            ("nexus-brain", "qwen3.8:27b", None),
            ("openai", "gpt-5.4-mini", 2400000),
            ("deepseek", "deepseek-flash", None),
        ])

    def test_v2_written_from_legacy_loads_back_the_same(self):
        profile = {"name": "lynx", "memory": {"notes_db": "/var/lib/noobia/memory/notes.db", "seed": "I am Lynx."},
                   "paths": {"events_db": "/var/lib/noobia/autonomy/events.db", "notes_db": "x"}}
        autonomy = {"aigel": {"url": "http://10.0.0.6:112/api/v1/chunk", "hmac_secret_file": "/etc/s"},
                    "trigger": {"window_s": 120.0}}
        legacy = self.noob.Noob.from_legacy(profile, self.write("noob.json", profile), self.write("autonomy.json", autonomy),
                                            self.write("brain.json", {"backends": []}))
        v2 = legacy.to_v2()
        self.assertEqual((v2["version"], v2["memory"]["seed"], v2["paths"]), (2, "I am Lynx.",
                                                                            {"events_db": "/var/lib/noobia/autonomy/events.db"}))
        self.assertNotIn("legacy", v2)
        again = self.noob.Noob.load(self.write("v2.json", v2))
        self.assertEqual(again.autonomy_config(), legacy.autonomy_config())
        self.assertEqual(again.memory_db, legacy.memory_db)

    def test_describe_never_prints_secrets(self):
        (self.root / "k").write_text("topsecret")
        n = self.noob.Noob.load(self.write("noob.json", {"version": 2, "name": "x", "keys": {"brain": str(self.root / "k")}}))
        self.assertNotIn("topsecret", json.dumps(n.describe()))
        self.assertEqual(n.describe()["keys"], {"brain": True})



class WithAutonomyTest(unittest.TestCase):
    def test_round_trip_keeps_services_named(self):
        from noob import Noob
        v2 = {"version": 2, "name": "lynx", "services": {"aigel": "Nexus:112"},
              "keys": {"aigel": "/etc/noobia/aigel-lynx.secret"}, "logs": {"view": "/var/log/lynx/messages"},
              "autonomy": {"trigger": {"window_s": 120.0}, "aigel_enabled": False, "interval_s": 1.0}}
        cfg = Noob.from_v2(v2).autonomy_config()
        cfg["trigger"]["window_s"] = 90.0
        cfg["aigel"]["url"] = "http://10.0.0.1:112/api/v1/chunk"   # never written back as an IP
        back = Noob.with_autonomy(v2, cfg)
        self.assertEqual(back["services"]["aigel"], "Nexus:112")
        self.assertEqual(back["autonomy"]["trigger"]["window_s"], 90.0)
        self.assertIs(back["autonomy"]["aigel_enabled"], False)
        self.assertNotIn("host", back["autonomy"])
        self.assertEqual(Noob.from_v2(back).autonomy_config(), cfg | {"aigel": Noob.from_v2(v2).autonomy_config()["aigel"]})
        self.assertEqual(v2["autonomy"]["trigger"]["window_s"], 120.0)  # the input is not changed

if __name__ == "__main__":
    unittest.main()
