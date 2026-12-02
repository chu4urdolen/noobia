#!/usr/bin/env python3
"""Unit tests for common/autonomy/tool_registry.py."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from common.autonomy.tool_registry import ToolRegistry, install_tool


class TestToolRegistry(unittest.TestCase):
    def test_single_file_dropin_auto_discovered_and_executed(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg = ToolRegistry([tmp])
            self.assertEqual(reg.discover(), {})

            # Drop a new tool into the directory -> immediately discovered with zero restart
            install_tool(
                "greet_noob",
                "Greet a fellow Noob by name.",
                "import json, sys\nd = json.loads(sys.stdin.read() or '{}')\nprint(json.dumps({'ok': True, 'msg': 'Hi ' + d.get('who', 'friend')}))\n",
                parameters={
                    "type": "object",
                    "properties": {"who": {"type": "string"}},
                    "required": [],
                    "additionalProperties": False,
                },
                target_dir=tmp,
            )

            defs = reg.definitions()
            self.assertEqual(len(defs), 1)
            self.assertEqual(defs[0]["name"], "greet_noob")

            res = reg.run("greet_noob", {"who": "Lynx"})
            self.assertTrue(res["ok"])
            self.assertEqual(res["msg"], "Hi Lynx")

    def test_manifest_pair_and_precedence(self):
        with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
            p1 = Path(d1)
            (p1 / "ping_test.json").write_text(json.dumps({
                "description": "Base ping",
                "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
            }))
            sh1 = p1 / "ping_test.sh"
            sh1.write_text("#!/bin/sh\necho '{\"ok\": true, \"v\": 1}'\n")
            sh1.chmod(0o755)

            # Second dir overrides first dir
            install_tool("ping_test", "Override ping", "print('{\"ok\": true, \"v\": 2}')\n", target_dir=d2)
            reg = ToolRegistry([d1, d2])
            res = reg.run("ping_test", {})
            self.assertEqual(res["v"], 2)

    def test_invalid_names_and_exclusions_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                install_tool("Bad-Name!", "desc", "print(1)", target_dir=tmp)
            install_tool("safe_tool", "desc", "print('ok')", target_dir=tmp)
            reg = ToolRegistry([tmp])
            res = reg.run("safe_tool", {}, exclude=frozenset({"safe_tool"}))
            self.assertFalse(res["ok"])


if __name__ == "__main__":
    unittest.main()
