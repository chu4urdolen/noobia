import base64
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import wakecheck as wc

ROW = {"iris": {"online": True, "boot_id": "b1"}}


class WakeCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "state.json"
        self.now, self.problems, self.up = 10_000.0, [], 300.0
        self.lines, self.told, self.reachable = [], [], "Banshee"

    def make(self):
        def tell(about, message, first=None):
            self.told.append(message)
            return self.reachable
        return wc.WakeCheck(check=lambda k: {"boot_id": "b1", "uptime_s": self.up, "problems": list(self.problems)},
                            tell=tell, write=lambda k, line: self.lines.append(line),
                            state_file=self.file, clock=lambda: self.now)

    def tick(self, w, seconds=0):
        self.now += seconds
        self.up += seconds
        w.tick(ROW)

    def test_rose_pause_is_recorded_and_never_queues_a_turn(self):
        w = self.make()
        w.check = lambda key: {"boot_id": "b1", "uptime_s": 400, "paused": True, "resting": True, "problems": self.problems}
        row = {"rose": ROW["iris"]}
        w.tick(row)
        self.assertTrue(w.state["rose"]["resting"])
        self.assertTrue(w.state["rose"]["paused"])
        self.assertEqual((self.lines, self.told), ([], []))
        self.problems = ["rose-chat.service is not active"]
        row = {"rose": {"online": True, "boot_id": "b2"}}
        w.check = lambda key: {"boot_id": "b2", "uptime_s": 400, "paused": True, "problems": self.problems}
        w.tick(row)
        self.assertFalse(self.told)
        self.now += 61
        w.tick(row)
        self.assertTrue(self.told)
        self.assertEqual(self.lines, [])

    def test_healthy_noob_gets_one_line_and_the_forge_is_left_alone(self):
        w = self.make()
        self.tick(w)
        self.tick(w, 600)
        self.assertEqual(len(self.lines), 1)
        self.assertIn("found nothing wrong", self.lines[0])
        self.assertIsNotNone(wc.sense.parse_line(self.lines[0]))
        self.assertEqual(self.told, [])

    def test_it_waits_for_the_machine_to_settle(self):
        self.up = 30.0
        w = self.make()
        self.tick(w)
        self.assertEqual(self.lines, [])
        self.tick(w, 215)
        self.assertEqual(len(self.lines), 1)

    def test_a_passing_problem_is_not_reported(self):
        self.problems = ["her agent is not running"]
        w = self.make()
        self.tick(w)
        self.problems = []
        self.tick(w, 61)
        self.assertEqual(self.told, [])
        self.assertIn("nothing wrong", self.lines[0])

    def test_it_keeps_pinging_until_someone_gets_it_then_reports_the_repair(self):
        self.problems, self.reachable = ["her agent is not running"], None
        w = self.make()
        self.tick(w)
        for _ in range(3):
            self.tick(w, 61)
        self.assertEqual(len(self.told), 3)
        self.reachable = "Aria"
        self.tick(w, 61)
        self.tick(w, 301)                    # known now: no more pings about the same boot
        self.assertEqual(len(self.told), 4)
        w = self.make()                      # a restart of the service remembers
        self.problems = []
        self.tick(w, 301)
        self.assertIn("well now", self.told[-1])
        self.tick(w, 301)
        self.assertEqual(len(self.told), 5)
        self.assertEqual(len(self.lines), 1)

    def test_offline_or_stale_is_not_checked(self):
        w = self.make()
        for row in ({"online": False}, {"online": True, "boot_id": "b1", "stale": True}):
            w.tick({"iris": row})
        self.assertEqual((self.lines, self.told), ([], []))

    def test_tell_forge_goes_down_the_list_and_never_to_the_noob_itself(self):
        asked = []

        def say(sender, name, message):
            asked.append(name)
            if name != "Dushich":
                raise LookupError("offline")
            return {"ok": True}
        with mock.patch.object(wc.ft, "say", say):
            self.assertEqual(wc.tell_forge("Argus", "x"), "Dushich")
            self.assertEqual(asked, ["Aria", "Banshee", "Gwyn", "Dushich"])
            asked.clear()
            wc.tell_forge("Iris", "x", first="Gwyn")
            self.assertEqual(asked[0], "Gwyn")

    def test_self_chosen_rest_and_maintenance_pause_are_independent(self):
        pause = self.file.parent / "autonomy.disable"
        rest = self.file.parent / "autonomy.rest"
        cfg = {"pause": str(pause), "rest": str(rest), "check_failed": False}
        arg = base64.b64encode(json.dumps(cfg).encode()).decode()
        for maintenance, resting in ((False, False), (False, True), (True, True), (True, False)):
            with self.subTest(maintenance=maintenance, resting=resting):
                if maintenance:
                    pause.touch()
                if resting:
                    rest.touch()
                else:
                    rest.unlink(missing_ok=True)
                output = subprocess.check_output([sys.executable, str(wc.HERE / "look.py"), arg],
                                                 text=True, timeout=10)
                report = json.loads(output)
                self.assertEqual(report["paused"], maintenance or resting)
                self.assertEqual(report["resting"], resting)

    def test_argus_boot_pack_runs_before_wake_line_retries_when_busy_and_reports_failure(self):
        events = []
        replies = [{"packed": False, "busy": True}, {"packed": True}]
        w = wc.WakeCheck(
            check=lambda key: {"boot_id": "b-argus-1", "uptime_s": 400, "problems": []},
            tell=lambda name, msg, first=None: None,
            pack=lambda key, bid: events.append(("pack", key, bid)) or replies.pop(0),
            write=lambda key, line: events.append(("write", key, line)),
            state_file=self.file, clock=lambda: self.now,
        )
        w.tick({"argus": {"online": True, "boot_id": "b-argus-1"}})
        self.assertEqual([e[0] for e in events], ["pack"])      # busy: did not write wake line yet
        self.now += wc.CONFIRM_S + 1
        w.tick({"argus": {"online": True, "boot_id": "b-argus-1"}})
        self.assertEqual([e[0] for e in events], ["pack", "pack", "write"])
        # Failure keeps old conversation and states it plainly; SSH unknown does not falsely claim kept
        events.clear()
        w.check = lambda key: {"boot_id": "b-argus-2", "uptime_s": 400, "problems": []}
        w.pack = lambda key, bid: {"packed": False, "kept_old": True, "problem": "Qwen busy"}
        w.tick({"argus": {"online": True, "boot_id": "b-argus-2"}})
        self.assertIn("Boot conversation pack-up failed (Qwen busy); your previous conversation was kept.", events[-1][2])
        events.clear()
        w.check = lambda key: {"boot_id": "b-argus-3", "uptime_s": 400, "problems": []}
        w.pack = lambda key, bid: {"packed": False, "unknown": True, "problem": "ssh timeout"}
        w.tick({"argus": {"online": True, "boot_id": "b-argus-3"}})
        self.assertIn("status unknown (ssh timeout)", events[-1][2])
        self.assertNotIn("was kept", events[-1][2])

    def test_probe_sees_a_missing_process_but_not_its_own_command(self):
        cfg = {"processes": {"ghost": "no-such-noob-worker-zz"}}
        arg = base64.b64encode(json.dumps(cfg).encode()).decode()
        run = subprocess.run([sys.executable, "-", arg], input=(wc.HERE / "look.py").read_text(),
                             capture_output=True, text=True, timeout=40)
        self.assertIn("ghost is not running", json.loads(run.stdout)["problems"])


if __name__ == "__main__":
    unittest.main()
