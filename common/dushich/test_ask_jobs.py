"""dushich_ask: Dushich is never cut off; the asker waits, then collects the answer later."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helper_mirror  # noqa: E402
import mcp  # noqa: E402
import status  # noqa: E402


class AskJobs(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def test_quick_answer_comes_back_in_the_same_call(self):
        job = mcp.ask_start([sys.executable, "-c", "print('done: atlas updated')"], self.dir)
        self.assertEqual(mcp.ask_wait(job, 20, self.dir), "done: atlas updated")

    def test_slow_work_returns_an_id_and_carries_on(self):
        job = mcp.ask_start([sys.executable, "-c", "import time; time.sleep(3); print('finished')"], self.dir)
        first = json.loads(mcp.ask_wait(job, 0.5, self.dir))
        self.assertEqual((first["id"], first["status"]), (job, "working"))
        self.assertEqual(mcp.ask_wait(job, 20, self.dir), "finished")      # he was never stopped

    def test_undispatched_ask_returns_early_and_remains_collectible(self):
        job = mcp.ask_start(
            [sys.executable, "-c", "import time; time.sleep(2); print('finished')"], self.dir
        )
        notice = json.loads(mcp.ask_wait(job, 20, self.dir, queue_notice_s=0))
        self.assertEqual((notice["id"], notice["status"]), (job, "pending"))
        self.assertEqual(mcp.ask_wait(job, 20, self.dir), "finished")

    def test_dispatched_ask_uses_normal_wait(self):
        job = mcp.ask_start(
            [sys.executable, "-c", "import time; time.sleep(1); print('finished')"], self.dir
        )
        (self.dir / f"{job}.dispatched").touch()
        self.assertEqual(mcp.ask_wait(job, 20, self.dir, queue_notice_s=0), "finished")
        self.assertFalse((self.dir / f"{job}.dispatched").exists())

    def test_waiting_for_ada_is_told_early_and_stays_collectible(self):
        job = mcp.ask_start([sys.executable, "-c", "import time; time.sleep(2); print('finished')"], self.dir)
        (self.dir / f"{job}.dispatched").touch()
        with mock.patch.object(mcp, "ask_place", return_value="ada_busy"):
            notice = json.loads(mcp.ask_wait(job, 20, self.dir, queue_notice_s=0))
        self.assertEqual((notice["id"], notice["status"]), (job, "waiting_for_ada"))
        self.assertEqual(mcp.ask_wait(job, 20, self.dir), "finished")
        for _ in range(50):                                        # the runner tidies up just after the answer
            if not list(self.dir.glob("*.pid")):
                break
            time.sleep(0.05)
        self.assertEqual(list(self.dir.glob("*.pid")), [])

    def test_place_is_claimed_only_when_known(self):
        procs = {10: {"ppid": 1, "argv": ["python3", "-c", "x", "dir", "JOB"]}, 11: {"ppid": 10, "argv": ["codex"]},
                 20: {"ppid": 1, "argv": ["codex"]}}
        mine, other = 'users:(("codex",pid=11,fd=4))', 'users:(("codex",pid=20,fd=4))'
        place = lambda client, holder, runner=10, job="JOB": status.ask_place(runner, job, procs, client, {"holder": holder})
        self.assertEqual(place(mine, "lynx"), "ada_busy")
        self.assertEqual(place(mine, "high"), "ada_busy")
        self.assertEqual(place(mine, "low"), "with_ada")           # his own turn, or another of Dushich's
        self.assertEqual(place(other, "lynx"), "")                 # somebody else's request
        self.assertEqual(place(mine, "lynx", job="OLD"), "")       # a reused process number

    def test_unknown_place_never_costs_the_answer(self):
        self.assertEqual(mcp.ask_place("20260101T000000-00000000", self.dir), "")

    def runner(self, job):
        """A stand-in for the helper: waits its turn, claims the ask, then 'thinks'."""
        return [sys.executable, "-c", "import sys,time; sys.path.insert(0, %r); import helper_mirror as h; time.sleep(1.5); "
                "h.mark_ask_dispatched(); open(%r, 'w').close(); time.sleep(1); print('finished')"
                % (str(Path(__file__).resolve().parent), str(self.dir / job))]

    def until(self, path):
        for _ in range(200):
            if path.exists():
                return
            time.sleep(0.05)
        self.fail(f"{path.name} never came")

    def test_cancel_before_he_begins_means_he_never_begins(self):
        job = mcp.ask_start(self.runner("began"), self.dir)
        self.until(self.dir / f"{job}.pid")
        self.assertEqual(json.loads(mcp.ask_cancel(job, self.dir))["status"], "cancelled")
        self.assertEqual(json.loads(mcp.ask_wait(job, 20, self.dir))["status"], "cancelled")
        self.until(self.dir / f"{job}.json")
        self.assertFalse((self.dir / "began").exists())
        for _ in range(100):                                     # and it stays so when the runner has tidied up
            if not (self.dir / f"{job}.dispatched").exists():
                break
            time.sleep(0.05)
        self.assertFalse((self.dir / f"{job}.dispatched").exists())
        self.assertEqual(json.loads(mcp.ask_wait(job, 5, self.dir))["status"], "cancelled")
        self.assertEqual(json.loads(mcp.ask_cancel(job, self.dir))["status"], "cancelled")

    def test_cancel_wins_even_if_the_runner_ends_at_once(self):
        job = "20261221T000001-0000000a"
        (self.dir / f"{job}.pid").write_text("0")
        link = mcp.os.link

        def link_and_runner_ends(source, target):
            link(source, target)
            (self.dir / f"{job}.json").write_text(json.dumps({"cancelled": True, "rc": 1, "out": "", "err": "x"}))
            target.unlink()
        with mock.patch.object(mcp.os, "link", link_and_runner_ends):
            self.assertEqual(json.loads(mcp.ask_cancel(job, self.dir))["status"], "cancelled")

    def test_once_begun_he_is_never_cut_off(self):
        job = mcp.ask_start(self.runner("began"), self.dir)
        self.until(self.dir / "began")
        self.assertEqual(json.loads(mcp.ask_cancel(job, self.dir))["status"], "begun")
        self.assertEqual(mcp.ask_wait(job, 20, self.dir), "finished")
        self.assertEqual(json.loads(mcp.ask_cancel(job, self.dir))["status"], "finished")

    def test_begin_and_cancel_can_never_both_win(self):
        for n in range(200):
            job, marker = f"20261221T000000-{n:08x}", self.dir / f"20261221T000000-{n:08x}.dispatched"
            (self.dir / f"{job}.pid").write_text("0")
            begun = []

            def begin():
                try:
                    helper_mirror.mark_ask_dispatched()
                    begun.append(True)
                except SystemExit:
                    begun.append(False)
            with mock.patch.dict("os.environ", {"NOOBIA_HELPER_ASK_DISPATCHED": str(marker)}):
                thread = threading.Thread(target=begin)
                thread.start()
                told = json.loads(mcp.ask_cancel(job, self.dir))["status"]
                thread.join()
            self.assertEqual((told, begun[0]), ("begun", True) if begun[0] else ("cancelled", False))

    def test_cancel_of_an_unknown_ask_says_so(self):
        with self.assertRaisesRegex(ValueError, "no unfinished"):
            mcp.ask_cancel("20260101T000000-00000000", self.dir)

    def test_failure_is_reported(self):
        job = mcp.ask_start([sys.executable, "-c", "import sys; sys.exit('no conversation')"], self.dir)
        with self.assertRaisesRegex(ValueError, "no conversation"):
            mcp.ask_wait(job, 20, self.dir)

    def test_no_limits_in_what_he_is_told(self):
        text = helper_mirror.HELPER_CAN.format(who="Aria")
        self.assertIn("full tools", text)
        for limit in ("Do not use tools", "read-only", "minutes", "Ask first"):
            self.assertNotIn(limit, text)
        self.assertIsNone(helper_mirror.HELPER_TURN_S)
        self.assertEqual(mcp.ASK_WAIT_S, 600)

    def test_ask_and_wait_are_offered(self):
        names = [t["name"] for t in mcp.tools("Gwyn")]
        self.assertIn("dushich_ask_wait", names)
        ask = next(t for t in mcp.tools("Gwyn") if t["name"] == "dushich_ask")
        self.assertNotIn("without", ask["description"])


if __name__ == "__main__":
    unittest.main()
