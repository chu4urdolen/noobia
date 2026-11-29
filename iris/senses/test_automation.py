import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from automation import connect, run_once, set_rule


class AutomationTest(unittest.TestCase):
    def test_offline_rule_replay_and_feedback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / "scripts"
            scripts.mkdir()
            (scripts / "glow.py").write_text("print('glow')\n")
            db = connect(root / "senses.sqlite3")
            try:
                db.execute("CREATE TABLE events (id TEXT PRIMARY KEY,utc TEXT,source TEXT,"
                           "kind TEXT,raw TEXT,delivered INTEGER)")
                set_rule(db, "sound", "MIC_LOUD", "glow", scripts)
                with db:
                    db.execute("INSERT INTO events VALUES(?,?,?,?,?,0)",
                               ("iris-a", "2026-11-29T00:00:00Z", "iris.esp32",
                                "MIC_LOUD", "heard a sound"))
                calls = []
                def runner(command, **kwargs):
                    calls.append((command, json.loads(kwargs["input"])))
                    return type("Result", (), {"returncode": 0, "stdout": "ok", "stderr": ""})()
                self.assertEqual(run_once(db, scripts, root / "disable", runner)["runs"], 1)
                self.assertEqual(run_once(db, scripts, root / "disable", runner)["runs"], 0)
                self.assertEqual(len(calls), 1)
                result = db.execute("SELECT source,raw FROM events WHERE kind='AUTOMATION_RESULT'").fetchone()
                self.assertEqual(result[0], "neo.automation")
                self.assertEqual(json.loads(result[1])["state"], "ok")
                (root / "disable").touch()
                self.assertEqual(run_once(db, scripts, root / "disable", runner)["state"], "disabled")
            finally:
                db.close()

    def test_interrupted_action_becomes_unknown_without_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / "scripts"
            scripts.mkdir()
            (scripts / "glow.py").write_text("print('glow')\n")
            db = connect(root / "senses.sqlite3")
            try:
                db.execute("CREATE TABLE events (id TEXT PRIMARY KEY,utc TEXT,source TEXT,"
                           "kind TEXT,raw TEXT,delivered INTEGER)")
                set_rule(db, "sound", "MIC_LOUD", "glow", scripts)
                with db:
                    db.execute("INSERT INTO events VALUES(?,?,?,?,?,0)",
                               ("iris-a", "2026-11-29T00:00:00Z", "iris.esp32",
                                "MIC_LOUD", "heard a sound"))
                def interrupted(*_args, **_kwargs):
                    raise KeyboardInterrupt()
                with self.assertRaises(KeyboardInterrupt):
                    run_once(db, scripts, root / "disable", interrupted)
                self.assertEqual(run_once(db, scripts, root / "disable", interrupted)["runs"], 0)
                self.assertEqual(db.execute("SELECT state FROM automation_runs").fetchone()[0], "unknown")
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
