"""Unit tests for common/autonomy/config.py."""

import unittest
from pathlib import Path
import tempfile
import json

from common.autonomy.config import (
    TriggerConfig,
    HarnessConfig,
    get_default_autonomy_config,
    load_autonomy_config,
    save_autonomy_config,
    validate_autonomy_config,
    extract_trigger_config,
    update_trigger_config,
)


class TestCommonAutonomyConfig(unittest.TestCase):
    def test_default_config_structure(self):
        cfg = get_default_autonomy_config("testnoob")
        self.assertEqual(cfg["host"], "testnoob")
        self.assertIn("trigger", cfg)
        self.assertIn("window_s", cfg["trigger"])
        self.assertIn("priority_threshold", cfg["trigger"])
        self.assertIn("priority_mode", cfg["trigger"])
        self.assertIn("harness", cfg)

    def test_validation(self):
        valid_cfg = get_default_autonomy_config("lynx")
        ok, errors = validate_autonomy_config(valid_cfg)
        self.assertTrue(ok)
        self.assertEqual(len(errors), 0)

        invalid_cfg = {"host": "lynx", "trigger": {"window_s": -5, "priority_mode": "bogus"}}
        ok, errors = validate_autonomy_config(invalid_cfg)
        self.assertFalse(ok)
        self.assertTrue(any("window_s" in e for e in errors))
        self.assertTrue(any("priority_mode" in e for e in errors))

    def test_extract_and_update(self):
        cfg = get_default_autonomy_config("iris")
        extracted = extract_trigger_config(cfg)
        self.assertEqual(extracted["window_s"], 20.0)
        self.assertEqual(extracted["priority_mode"], "sum")

        updated = update_trigger_config(cfg, {
            "window_s": 45.0,
            "max_lines": 30,
            "priority_threshold": 50,
            "priority_mode": "legacy",
            "volume_resets_priority": False,
            "carry_priority": True,
        })
        self.assertEqual(updated["trigger"]["window_s"], 45.0)
        self.assertEqual(updated["trigger"]["max_lines"], 30)
        self.assertEqual(updated["trigger"]["priority_threshold"], 50)
        self.assertEqual(updated["trigger"]["priority_mode"], "legacy")
        self.assertEqual(updated["trigger"]["volume_resets_priority"], False)
        self.assertEqual(updated["trigger"]["carry_priority"], True)

    def test_load_and_save(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tdir = Path(tmpdir)
            cfg = get_default_autonomy_config("bee")
            cfg["trigger"]["window_s"] = 12.5
            path = save_autonomy_config("bee", cfg, config_dir=tdir)
            self.assertTrue(path.exists())

            loaded = load_autonomy_config("bee", config_dir=tdir)
            self.assertEqual(loaded["trigger"]["window_s"], 12.5)
            self.assertEqual(loaded["host"], "bee")


if __name__ == "__main__":
    unittest.main()
