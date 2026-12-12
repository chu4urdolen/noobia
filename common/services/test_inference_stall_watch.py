"""Offline tests for inference_stall_watch: the decision and the choice of Noob."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inference_stall_watch as w  # noqa: E402

NOW = 10_000.0
IDLE = [(NOW - s, 0) for s in range(600, -1, -30)]
BUSY = [(NOW - s, 0 if s else 95) for s in range(600, -1, -30)]


class Judge(unittest.TestCase):
    def test_tonights_deadlock_is_a_stall(self):
        v = w.judge(NOW, wait_s=4559, last_ok=NOW - 4500, started=0, gpu=IDLE)
        self.assertTrue(v["stalled"], v)

    def test_long_healthy_job_is_not(self):
        # 220 s was the longest healthy job in 7 days; it keeps the GPU busy.
        self.assertFalse(w.judge(NOW, 220, NOW - 220, 0, BUSY)["stalled"])

    def test_ten_minutes_with_idle_gpu_is_a_stall(self):
        self.assertFalse(w.judge(NOW, 300, NOW - 300, 0, IDLE)["stalled"])
        self.assertTrue(w.judge(NOW, 605, NOW - 605, 0, IDLE)["stalled"])

    def test_busy_gpu_is_never_a_stall(self):
        self.assertFalse(w.judge(NOW, 900, NOW - 900, 0, BUSY)["stalled"])

    def test_recent_success_is_not(self):
        self.assertFalse(w.judge(NOW, 900, NOW - 40, 0, IDLE)["stalled"])

    def test_too_few_gpu_samples_waits(self):
        self.assertFalse(w.judge(NOW, 900, None, 0, IDLE[-2:])["stalled"])

    def test_nothing_in_flight_is_not(self):
        self.assertFalse(w.judge(NOW, 0, None, 0, IDLE)["stalled"])


class Journal(unittest.TestCase):
    def test_reads_last_generation_success_only(self):
        text = "\n".join([
            'ollama[1]: [GIN] 2026/12/04 - 22:07:16 | 200 |  56.46s | 127.0.0.1 | POST     "/v1/responses"',
            'ollama[1]: [GIN] 2026/12/04 - 22:08:00 | 200 |  2.1ms | 127.0.0.1 | GET      "/api/ps"',
            'ollama[1]: [GIN] 2026/12/04 - 22:09:00 | 200 |  22ms | 127.0.0.1 | POST     "/api/embed"',
            'ollama[1]: [GIN] 2026/12/04 - 22:12:27 | 500 |   5m0s | 127.0.0.1 | POST     "/v1/responses"',
        ])
        ok = w.last_ok_epoch(text)
        self.assertEqual(w.datetime.fromtimestamp(ok).strftime("%H:%M:%S"), "22:07:16")


class Pick(unittest.TestCase):
    QUOTA = [
        {"agent": "Aria", "windows": [{"window": "5-hour", "remaining_pct": 92}, {"window": "weekly", "remaining_pct": 48}]},
        {"agent": "Banshee", "windows": [{"window": "5-hour", "remaining_pct": 100}, {"window": "weekly", "remaining_pct": 2}]},
        {"agent": "Gwyn", "windows": [{"window": "5-hour", "remaining_pct": 81}, {"window": "weekly", "remaining_pct": 47}]},
    ]
    WHO = {"noobs": {n: {"online": True, "conversation_id": "c"} for n in ("aria", "banshee", "gwyn")}}

    def test_most_tokens_above_the_lines(self):
        self.assertEqual(w.pick(self.QUOTA, self.WHO, set()), "Aria")  # Banshee: weekly below 3 %

    def test_next_noob_after_the_first(self):
        self.assertEqual(w.pick(self.QUOTA, self.WHO, {"Aria"}), "Gwyn")

    def test_no_open_conversation_no_alert(self):
        self.assertIsNone(w.pick(self.QUOTA, {"noobs": {}}, set()))

    def test_messages_fit_forge_talk_and_lynx(self):
        v = w.judge(NOW, 4559, NOW - 4500, 0, IDLE)
        self.assertLess(len(w.message(v)), 1500)
        self.assertLess(len(w.stall_notice(v, "Aria")), 1500)
        self.assertLess(len(w.RECOVERED), 1500)


if __name__ == "__main__":
    unittest.main()
