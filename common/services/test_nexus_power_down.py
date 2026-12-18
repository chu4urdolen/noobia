from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import nexus_power_down as down  # noqa: E402
import nexus_power_watch as power  # noqa: E402

FOUR = list(down.ON_NEXUS)


class PowerDown(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.db = power.connect(Path(box.name) / "p.db")
        self.addCleanup(self.db.close)
        self.off, self.nexus, self.stuck = [], [], ()

    def cut(self, words=power.OUT):
        power.record_cut(self.db, words, 1)

    def ready(self, name, live=True, who=FOUR):
        return down.ready(self.db, name, live=lambda: live, who=lambda: who)

    def shutdown(self, name, live=lambda: True, **more):
        return down.shutdown(self.db, name, live=live, who=lambda: FOUR, off=lambda n, *_: self.off.append(n) or (n not in self.stuck, f"{n} tried"),
                             last=lambda: self.nexus.append(1) or 0, say=lambda t: None, **more)

    def nothing_off(self):
        self.assertEqual((self.off, self.nexus), ([], []))

    def test_without_a_power_cut_nothing_can_be_switched_off(self):
        self.assertFalse(self.ready("Gwyn")["ok"])
        self.assertFalse(self.shutdown("Gwyn")["ok"])
        self.cut()
        self.assertFalse(self.ready("Gwyn", live=False)["ok"])          # the UPS says mains
        for n in FOUR:
            self.ready(n)
        self.assertFalse(self.shutdown("Gwyn", live=lambda: False)["ok"])
        self.nothing_off()

    def test_only_the_last_one_ready_switches_off_lynx_iris_then_nexus(self):
        self.cut()
        for n in FOUR[:3]:
            self.assertFalse(self.ready(n)["you_shut_down"])
        self.assertIn("still working: Dushich", self.shutdown("Gwyn")["reason"])
        self.assertIn("not said you are ready", self.shutdown("Dushich")["reason"])
        self.assertTrue(self.ready("Dushich")["you_shut_down"])
        self.assertTrue(self.shutdown("Dushich", check=True)["ok"])
        self.nothing_off()
        self.assertTrue(self.shutdown("Dushich")["ok"])
        self.assertEqual((self.off, self.nexus), (["Lynx", "Iris"], [1]))

    def test_the_claim_lasts_as_long_as_its_process_and_no_longer(self):
        self.cut()
        cut = power.open_cut(self.db)
        other = down.subprocess.Popen(["sleep", "60"])
        self.addCleanup(other.kill)
        self.assertTrue(down.claim(self.db, cut, "Aria", other.pid))
        for n in FOUR:
            self.ready(n)
        self.assertIn("another Noob", self.shutdown("Gwyn")["reason"])
        self.nothing_off()
        other.kill(), other.wait()
        self.assertTrue(self.shutdown("Gwyn")["ok"])

    def test_it_stops_if_the_claim_is_lost_and_leaves_the_new_one_alone(self):
        self.cut(power.LOW)
        self.ready("Gwyn")

        def live():
            if self.off:
                self.db.execute("UPDATE cut SET claimed_by='Aria:1:1'")
            return True
        self.assertIn("taken over", self.shutdown("Gwyn", live=live)["reason"])
        self.assertEqual((self.off, self.nexus, power.open_cut(self.db)["claimed_by"]), (["Lynx"], [], "Aria:1:1"))

    def test_it_stops_when_a_machine_is_not_certainly_off_unless_told_to_go_on(self):
        self.cut()
        for n in FOUR:
            self.ready(n)
        self.stuck = ("Iris",)
        self.assertIn("--anyway", self.shutdown("Gwyn")["reason"])
        self.assertEqual((self.off, self.nexus), (["Lynx", "Iris"], []))
        self.assertTrue(self.shutdown("Gwyn", anyway=True)["ok"])
        self.assertEqual((self.off, self.nexus), (["Lynx", "Iris", "Iris"], [1]))      # Lynx was off already

    def test_after_the_last_call_nexus_goes_off_properly_even_if_the_others_cannot_be_reached(self):
        self.cut(power.LOW)
        self.ready("Gwyn")
        self.stuck = ("Lynx", "Iris")
        self.assertTrue(self.shutdown("Gwyn")["ok"])
        self.assertEqual(self.nexus, [1])

    def test_an_absent_noob_and_the_last_call_hold_nobody_up(self):
        self.cut()
        self.assertTrue(self.ready("Gwyn", who=["Gwyn"])["you_shut_down"])
        self.assertFalse(self.shutdown("Gwyn")["ok"])
        self.cut(power.LOW)
        self.assertTrue(self.shutdown("Gwyn")["ok"])

    def test_it_stops_when_the_mains_comes_back_and_can_be_done_again(self):
        self.cut(power.LOW)
        self.ready("Gwyn")
        answers = iter([True, True, False])         # at the start, before Lynx, before Iris
        result = self.shutdown("Gwyn", live=lambda: next(answers))
        self.assertIn("mains power is back", result["reason"])
        self.assertEqual((self.off, self.nexus), (["Lynx"], []))
        self.assertTrue(self.shutdown("Gwyn")["ok"])

    def test_a_cut_is_over_after_the_all_clear_or_another_boot(self):
        self.cut()
        self.ready("Gwyn")
        self.cut(power.BACK)
        self.assertIsNone(power.open_cut(self.db))
        self.cut()
        self.assertEqual(down.state(self.db)[1], [])
        with mock.patch.object(power, "boot_id", return_value="another"):
            self.assertIsNone(power.open_cut(self.db))

    def test_the_cut_may_end_while_a_machine_is_being_switched_off(self):
        self.cut()
        for n in FOUR:
            self.ready(n)
        result = down.shutdown(self.db, "Gwyn", live=lambda: True, who=lambda: FOUR, off=lambda *_: self.cut(power.BACK) or (False, "Lynx?"),
                               last=lambda: self.nexus.append(1) or 0, say=lambda t: None)
        self.assertIn("mains power is back", result["reason"])
        self.assertEqual(self.nexus, [])

    def test_the_wake_up_line_knows_a_power_cut(self):
        path = Path(self.db.execute("PRAGMA database_list").fetchone()[2])
        self.cut(power.LOW)
        self.ready("Gwyn")
        self.stuck = ("Iris",)
        self.shutdown("Gwyn")
        with mock.patch.object(power, "DB", path), mock.patch.object(power.NutClient, "read", return_value={"st": "OL CHRG"}) as ups:
            self.assertTrue(down.after_cut("Lynx", 100))
            self.assertFalse(down.after_cut("Iris", 100))           # never confirmed
            self.assertFalse(down.after_cut("Lynx", 9000))          # an older cut
            ups.return_value = {"st": "OB"}
            self.assertFalse(down.after_cut("Lynx", 100))
        with mock.patch.object(power, "DB", path.with_name("none.db")):
            self.assertFalse(down.after_cut("Lynx", 100))

    def test_it_runs_on_its_own_and_only_when_it_may(self):
        path = Path(self.db.execute("PRAGMA database_list").fetchone()[2])
        with mock.patch.object(power, "DB", path), \
                mock.patch.object(down.subprocess, "Popen") as started, \
                mock.patch("builtins.print"):
            with mock.patch.object(down, "shutdown", side_effect=[{"ok": False}, {"ok": True}, {"ok": True}, {"ok": True}]) as asked:
                codes = [down.command("shutdown", "Gwyn"), down.command("shutdown", "Gwyn", check=True),
                         down.command("shutdown", "Gwyn", here=True), down.command("shutdown", "Gwyn")]
        self.assertEqual(codes, [3, 0, 0, 0])
        self.assertEqual([c.args[2] for c in asked.call_args_list], [True, True, False, True])
        self.assertEqual(started.call_count, 1)
        self.assertTrue(started.call_args.kwargs["start_new_session"])
        self.assertEqual(started.call_args.args[0][2:], ["shutdown", "--by", "Gwyn", "--here"])

    def test_it_waits_for_a_running_and_a_waiting_thought(self):
        with tempfile.TemporaryDirectory() as jobs:
            wait = down.WAIT.format(jobs=jobs).replace("-lt 90", "-lt 1").replace("sync;", "echo $i")
            for name, waited in (("a.done", "0"), ("b.pending", "1"), ("c.running", "1")):
                (Path(jobs) / name).touch()
                self.assertEqual(down.subprocess.run(["sh", "-c", wait], capture_output=True, text=True).stdout.strip(), waited, name)
                (Path(jobs) / name).unlink()

    def test_off_means_accepted_and_then_silent(self):
        def result(*answers):
            asked, it = [], iter(answers)
            answer = down.switch_off("Lynx", "lynx_ssh", "off", lambda kind, command, timeout: asked.append(command) or next(it), lambda s: None)
            return answer, asked
        yes, gone = (0, ""), (255, "")
        self.assertEqual(result(yes, (0, "ACCEPTED\n"), yes, gone, gone, gone)[0], (True, "Lynx accepted the switch-off and then went silent"))
        self.assertFalse(result(yes, (255, ""), gone, gone, gone)[0][0])                    # the link broke: proves nothing
        self.assertEqual(result(gone)[1], ["true"])                                          # nothing sent
        self.assertIn("still answers", result(yes, (0, "ACCEPTED"), *[gone, yes] * 9)[0][1])  # a shaky link is not off


if __name__ == "__main__":
    unittest.main()
