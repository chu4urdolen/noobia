"""Offline tests for noobia-quota: parsing each provider's figures and the hook outputs."""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import quota  # noqa: E402


class Sources(unittest.TestCase):
    def test_codex_usage_limit_reached(self):
        """Aria, 2026-12-09: Codex writes a record without windows and a turn ending in usage_limit_exceeded."""
        from datetime import datetime
        def turn_refused(day):
            return {"timestamp": "2026-12-09T17:57:19Z", "type": "event_msg", "payload": {"type": "task_complete", "error": {
                "message": f"You\u2019ve hit your usage limit. Upgrade to Pro, visit the usage page or try again at {day} 6:51 PM.",
                "codex_error_info": "usage_limit_exceeded"}}}
        empty = {"timestamp": "2026-12-09T17:57:18Z", "payload": {"rate_limits": {"primary": None, "secondary": None}}}
        old = {"timestamp": "2026-12-06T20:00:00Z", "payload": {"rate_limits": {
            "primary": {"used_percent": 40.0, "window_minutes": 300, "resets_at": time.time() + 3600}}}}
        for day, expect in (("Dec 10th, 2099", 0), ("Dec 10th, 2020", 60)):
            with self.subTest(day=day), tempfile.TemporaryDirectory() as home:
                path = Path(home, "sessions/2026/12/09/rollout-x.jsonl")
                path.parent.mkdir(parents=True)
                path.write_text("".join(json.dumps(x) + "\n" for x in (old, empty, turn_refused(day))))
                got = quota.codex(Path(home))
                self.assertEqual(got["windows"][0]["remaining_pct"], expect)
                if expect == 0:
                    self.assertEqual(got["windows"][0]["resets_at"], datetime(2099, 12, 10, 18, 51).timestamp())

    def test_a_bare_reset_time_counts_from_the_refused_turn(self):
        """Aria, 2026-12-21: "try again at 1:55 AM" (no date) kept her at 0% all the next day."""
        from datetime import datetime, timezone
        now = datetime.now().replace(second=0, microsecond=0)
        def line(wrote, reset):
            return json.dumps({"timestamp": wrote.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                               "payload": {"error": {"codex_error_info": "usage_limit_exceeded",
                                                     "message": f"try again at {reset.strftime('%I:%M %p').lstrip('0')}."}}})
        from datetime import timedelta
        h = timedelta(hours=1)
        self.assertIsNone(quota.limited(line(now - 12 * h, now - 10 * h)))          # over: older records decide
        ahead = quota.limited(line(now - h, now + 2 * h))
        self.assertEqual(ahead["windows"][0]["resets_at"], (now + 2 * h).timestamp())

    def test_codex_rate_limits_and_reset_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            day = Path(tmp) / "sessions/2026/12/03"
            day.mkdir(parents=True)
            now = time.time()
            rl = {"primary": {"used_percent": 100.0, "window_minutes": 300, "resets_at": now - 10},
                  "secondary": {"used_percent": 16.0, "window_minutes": 10080, "resets_at": now + 86400}}
            (day / "rollout-x.jsonl").write_text(json.dumps({"timestamp": "2026-12-03T18:00:00Z",
                                                             "payload": {"rate_limits": rl}}) + "\n")
            q = quota.codex(Path(tmp))
        w = {x["window"]: x for x in q["windows"]}
        self.assertEqual(w["5-hour"]["remaining_pct"], 100)      # its reset time passed: full again
        self.assertEqual(w["weekly"]["remaining_pct"], 84)

    def test_antigravity_usage_table(self):
        out = ("Gemini Models\tWeekly Limit Remaining\t30%\t2026-12-08T20:45:56Z\n"
               "Gemini Models\tFive Hour Limit Remaining\t85%\t2026-12-04T00:23:49Z\n"
               "Claude and GPT models\tWeekly Limit Remaining\t100%\t1970-01-01T00:00:00Z\n")
        fake = type("R", (), {"stdout": out, "stderr": "", "returncode": 0})()
        with patch.object(quota.subprocess, "run", return_value=fake):
            q = quota.antigravity()
        self.assertEqual(q["model_family"], "Gemini Models")
        self.assertEqual([(w["window"], w["remaining_pct"]) for w in q["windows"]], [("5-hour", 85), ("weekly", 30)])


class Output(unittest.TestCase):
    Q = {"agent": "Banshee", "local": False, "windows": [quota.window("5-hour", 12, None), quota.window("weekly", 30, None)]}

    def test_line_warns_when_low(self):
        text = quota.line(self.Q)
        self.assertIn("5-hour 12%", text)
        self.assertIn("hand off", text)

    def test_until(self):
        self.assertEqual(quota.until(time.time() + 2 * 3600 + 17 * 60 + 30), "2h 17m")
        self.assertEqual(quota.until(time.time() + 3 * 86400 + 4 * 3600 + 60), "3d 4h")

    def test_badge(self):
        self.assertEqual(quota.badge(self.Q), "H/W: 12% / 30%")
        self.assertEqual(quota.badge({"local": True}), "Local: 100%")

    def test_hook_formats(self):
        with patch.object(quota, "get", return_value=self.Q):
            self.assertTrue(quota.hook("claude", "banshee").startswith("[noobia-quota] Banshee"))
            codex = json.loads(quota.hook("codex", "banshee"))
            self.assertEqual(codex["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
            with tempfile.TemporaryDirectory() as tmp, patch.object(quota, "STATE", Path(tmp)):
                with patch.object(quota.sys, "stdin") as stdin:
                    stdin.read.return_value = json.dumps({"conversationId": "c", "initialNumSteps": 4})
                    first = json.loads(quota.hook("agy", "banshee"))
                    again = json.loads(quota.hook("agy", "banshee"))     # same turn: only once
            self.assertIn("injectSteps", first)
            self.assertEqual(again, {})

    def test_rate_limit_backs_off_and_keeps_figures(self):
        calls = []
        def boom():
            calls.append(1)
            raise RuntimeError("HTTP Error 429: Too Many Requests")
        good = {"agent": "Gwyn", "local": False, "windows": self.Q["windows"], "checked": time.time() - 400,
                "measured": time.time() - 400}
        with tempfile.TemporaryDirectory() as tmp, patch.object(quota, "STATE", Path(tmp)), \
                patch.object(quota, "CACHE", Path(tmp) / "quota.json"), patch.dict(quota.SOURCES, {"gwyn": boom}):
            (Path(tmp) / "quota.json").write_text(json.dumps({"gwyn": good}))
            first = quota.get("gwyn")
            second = quota.get("gwyn", max_age=0)     # inside the back-off: no second call
        self.assertEqual(len(calls), 1)
        self.assertEqual(first["windows"], good["windows"])
        self.assertNotIn("failed", quota.line(first))   # 7-minute-old figures are still fine to show

    def test_hook_never_fails_the_prompt(self):
        with patch.object(quota, "get", side_effect=RuntimeError("offline")):
            self.assertIn("unavailable", quota.hook("claude", "gwyn"))


if __name__ == "__main__":
    unittest.main()
