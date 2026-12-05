"""Offline tests for lynx_selftest.judge and the history (no Lynx, no network)."""

import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lynx_selftest as st  # noqa: E402

HEALTHY = {
    "at": 1_000_000, "boot_id": "1f727d50-x", "uptime_s": 3600, "power_mode": "active",
    "battery": {"capacity": 75, "current_ma": 300, "temp_c": 33.9}, "thermal_mc": 44000,
    "services": {n: "started" for n in st.CORE + st.GUARDS},
    "queue": {"pending": 0, "running": 0, "done": 10, "oldest_waiting_s": None,
              "replies_quarantined": 0},
    "dbs": {n: {"present": True, "check": "ok"} for n in ("memory", "notes", "journal", "events", "reflexes")},
    "network": {"carrier": "1", "ipv4": True}, "cooling_blocked": {"cooling_device0": "0"},
    "last_sense_ago_s": 20, "reflexes": {"present": True, "enabled": 2, "executions": 5, "failed": 0,
                                         "last_run_ago_s": 60},
    "solitude": {"lonely": False, "quiet_min": 3, "last_contact_ts": 999_800},
    "outward_ago_s": {"thought": 100, "forge_say": None, "music": 5000, "initiative": None},
}
HEALTHY["boot_hashes"] = dict(st.boot_pins())
HEALTHY["boot_gate"] = {"/sbin/openrc-init": "ok", "/etc/init.d/lynx-health": "ok",
                        "/lib/ld-musl-aarch64.so.1": "ok", "/etc/runlevels/default/lynx-health": "ok"}


def status(results, aid):
    return next(r for r in results if r["id"] == aid)


class JudgeTest(unittest.TestCase):
    def probe(self, **changes):
        p = copy.deepcopy(HEALTHY)
        for key, value in changes.items():
            p[key] = value
        return p

    def test_healthy_lynx_passes_everything(self):
        results = st.judge(self.probe(), inference=True)
        self.assertEqual(st.overall(results), "pass", results)

    def test_unreachable_is_a_failure_not_a_crash(self):
        results = st.judge(None, "TimeoutExpired: ssh", inference=True)
        self.assertEqual(status(results, "reachable")["status"], "fail")
        self.assertEqual(st.overall(results), "fail")

    def test_guard_saving_after_the_cause_cleared_is_stuck(self):
        stuck = st.judge(self.probe(power_mode="saving too warm"))
        self.assertEqual(status(stuck, "power")["status"], "fail")
        hot = st.judge(self.probe(power_mode="saving too warm", thermal_mc=66000))
        self.assertEqual(status(hot, "power")["status"], "pass")
        manual = st.judge(self.probe(power_mode="saving manual"))
        self.assertEqual(status(manual, "power")["status"], "pass")

    def test_queue_waiting_long_while_active_fails(self):
        q = {"pending": 1, "running": 0, "done": 3, "oldest_waiting_s": 1200}
        self.assertEqual(status(st.judge(self.probe(queue=q)), "queue")["status"], "fail")
        resting = st.judge(self.probe(queue=q, power_mode="saving low_capacity", battery={"capacity": 10}))
        self.assertEqual(status(resting, "queue")["status"], "pass")

    def test_quarantined_replies_warn_and_point_at_the_dead_letter(self):
        q = {"pending": 0, "running": 0, "done": 3, "oldest_waiting_s": None, "replies_quarantined": 1}
        results = st.judge(self.probe(queue=q))
        self.assertEqual(status(results, "replies")["status"], "warn")
        self.assertIn(".reply.dead", status(results, "replies")["detail"])
        self.assertEqual(st.overall(results), "warn")  # an alert for a person, not a device failure

    def test_damaged_private_db_fails_without_reading_content(self):
        dbs = copy.deepcopy(HEALTHY["dbs"])
        dbs["journal"]["check"] = "*** in database main *** Page 3: btree problem"
        result = status(st.judge(self.probe(dbs=dbs)), "private_dbs")
        self.assertEqual(result["status"], "fail")
        self.assertIn("journal", result["detail"])

    def test_ceded_cooling_and_stopped_guard_fail(self):
        services = dict(HEALTHY["services"], **{"lynx-charge-guard": "stopped"})
        result = status(st.judge(self.probe(services=services, cooling_blocked={"cooling_device1": "1"})), "guards")
        self.assertEqual(result["status"], "fail")
        self.assertIn("lynx-charge-guard", result["detail"])
        self.assertIn("cooling_device1", result["detail"])

    def test_guard_disable_flag_warns_never_passes(self):
        result = status(st.judge(self.probe(guard_disable_flag_present=True)), "guards")
        self.assertEqual(result["status"], "warn")
        self.assertIn("/etc/lynx/power-thermal-guard.disable", result["detail"])
        power = status(st.judge(self.probe(guard_disable_flag_present=True)), "power")
        self.assertEqual(power["status"], "pass")  # a note, not a new assertion
        self.assertIn("bypassed", power["detail"])
        services = dict(HEALTHY["services"], **{"lynx-charge-guard": "stopped"})
        both = status(st.judge(self.probe(guard_disable_flag_present=True, services=services)), "guards")
        self.assertEqual(both["status"], "fail")
        self.assertIn("power-thermal-guard.disable", both["detail"])

    def test_a_failing_sense_fails_but_expected_down_does_not(self):
        broken = {"size": 900, "from": 100, "errors": {
            "power": {"count": 16, "last": '{"detail": "lynx-status schema is 3, expected 2", "ok": false}'},
            "bluetooth": {"count": 369, "last": "bluetoothd not answering"}}}
        result = status(st.judge(self.probe(sense_errors=broken)), "senses")
        self.assertEqual(result["status"], "fail")
        self.assertIn("power x16", result["detail"])
        self.assertNotIn("bluetooth x", result["detail"])
        only_bt = {"size": 900, "from": 100, "errors": {"bluetooth": {"count": 3, "last": "x"}}}
        ok = status(st.judge(self.probe(sense_errors=only_bt)), "senses")
        self.assertEqual(ok["status"], "pass")
        self.assertIn("expected down: bluetooth", ok["detail"])

    def test_sense_failures_in_early_boot_only_warn(self):
        boot = {"size": 900, "from": 100, "errors": {"motion": {"count": 24, "last": "magnetometer sensor unavailable"}}}
        early = status(st.judge(self.probe(sense_errors=boot, uptime_s=6 * 60)), "senses")
        self.assertEqual(early["status"], "warn")
        self.assertIn("early boot", early["detail"])
        late = status(st.judge(self.probe(sense_errors=boot, uptime_s=40 * 60)), "senses")
        self.assertEqual(late["status"], "fail")

    def test_behaviour_loop_fails_and_calm_passes(self):
        conv = {"turns": 12, "summary_chars": 1124, "compactions": 157, "updated_ago_s": 30}
        loop = {"hour": {"lynx_speak": {"calls": 40, "fails": 0, "burst10": 30}}, "thoughts_hour": 40,
                "six_hours": {}, "conversation": conv}
        r = status(st.judge(self.probe(behaviour=loop)), "behaviour")
        self.assertEqual(r["status"], "fail")
        self.assertIn("possible loop: lynx_speak x30", r["detail"])
        calm = {"hour": {"speak": {"calls": 6, "fails": 0, "burst10": 3}}, "thoughts_hour": 20,
                "six_hours": {}, "conversation": conv}
        ok = status(st.judge(self.probe(behaviour=calm)), "behaviour")
        self.assertEqual(ok["status"], "pass")
        self.assertIn("157 compactions", ok["detail"])
        stuck = dict(calm, conversation=dict(conv, turns=40))
        self.assertEqual(status(st.judge(self.probe(behaviour=stuck)), "behaviour")["status"], "warn")
        failing = dict(calm, hour={"speak": {"calls": 8, "fails": 5, "burst10": 2}})
        self.assertIn("speak failing 5/8", status(st.judge(self.probe(behaviour=failing)), "behaviour")["detail"])

    def test_boot_pin_drift_fails(self):
        pins = st.boot_pins()
        if not pins:
            self.skipTest("the committed hand-off has no hash pins (V55); the gate test covers it")
        good = status(st.judge(self.probe(boot_hashes=dict(pins))), "boot_pins")
        self.assertEqual(good["status"], "pass")
        bad = dict(pins, **{"/etc/init.d/lynx-health": "b95a46d3" + "0" * 56})
        r = status(st.judge(self.probe(boot_hashes=bad)), "boot_pins")
        self.assertEqual(r["status"], "fail")
        self.assertIn("NEXT BOOT WOULD BE REFUSED", r["detail"])

    def test_without_pins_the_functional_gate_decides(self):
        gate = {"/sbin/openrc-init": "ok", "/etc/init.d/lynx-health": "ok", "/lib/ld-musl-aarch64.so.1": "ok",
                "/etc/runlevels/default/lynx-health": "ok"}
        with mock.patch.object(st, "boot_pins", lambda: {}):
            ok = status(st.judge(self.probe(boot_gate=gate)), "boot_pins")
            self.assertEqual(ok["status"], "pass")
            self.assertIn("no hash pins", ok["detail"])
            broken = dict(gate, **{"/etc/init.d/lynx-health": "does not parse"})
            self.assertEqual(status(st.judge(self.probe(boot_gate=broken)), "boot_pins")["status"], "fail")

    def test_reflexes_that_never_fired_warn(self):
        r = {"present": True, "enabled": 2, "executions": 0, "failed": 0, "last_run_ago_s": None}
        self.assertEqual(status(st.judge(self.probe(reflexes=r)), "reflexes")["status"], "warn")

    def test_loneliness_reflex(self):
        lonely = {"lonely": True, "quiet_min": 40, "last_contact_ts": HEALTHY["at"] - 2400}  # lonely for 25 min
        silent = st.judge(self.probe(solitude=lonely, outward_ago_s={"thought": 2000, "music": None}))
        self.assertEqual(status(silent, "loneliness")["status"], "fail")
        acted = st.judge(self.probe(solitude=lonely, outward_ago_s={"thought": 2000, "music": 120}))
        self.assertEqual(status(acted, "loneliness")["status"], "pass")
        fresh = {"lonely": True, "quiet_min": 16, "last_contact_ts": HEALTHY["at"] - 960}
        self.assertEqual(status(st.judge(self.probe(solitude=fresh, outward_ago_s={})), "loneliness")["status"], "pass")


class GuardPolicyTest(unittest.TestCase):
    """The canary runs the boot image's own parser (committed guard-policy-v55.sh) on a guards.conf."""
    GOOD = ("THERMAL_STOP_MILLIDEG=65000\nTHERMAL_HARD_CEILING_MILLIDEG=75000\nBATTERY_LOW_PERCENT=5\n"
            "BATTERY_STOP_MILLIDEG=60000\nREADS_TO_ACT=10\n")

    def run_probe(self, conf):
        import probe as pr
        text = st.committed(st.GUARD_POLICY)
        if not text:
            self.skipTest("guard-policy-v55.sh not committed")
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(f"{root}/etc/lynx")
            open(f"{root}/etc/alpine-release", "w").close()
            if conf is not None:
                with open(f"{root}/etc/lynx/guards.conf", "w") as f:
                    f.write(conf)
            with mock.patch.dict(os.environ, {"LYNX_POLICY_ROOT": root}), \
                    mock.patch.object(pr, "GUARD_POLICY_SH", text, create=True):
                got = pr.guard_policy()
            self.assertEqual(sorted(os.listdir(root)), ["etc"])   # read-only: nothing written
            return got

    def test_live_shape_passes(self):
        g = self.run_probe(self.GOOD)
        self.assertEqual(g, {"rc": 0, "battery": "60000", "thermal": "65000"})
        self.assertEqual(status(st.judge(dict(HEALTHY, guard_policy=g)), "guard_policy")["status"], "pass")

    def test_trailing_space_and_missing_file_fail(self):
        for conf in (self.GOOD.replace("READS_TO_ACT=10", "READS_TO_ACT=10 "), None):
            g = self.run_probe(conf)
            self.assertEqual(g["rc"], 1, conf)
            r = status(st.judge(dict(HEALTHY, guard_policy=g)), "guard_policy")
            self.assertEqual(r["status"], "fail")
            self.assertIn("INVALID", r["detail"])

    def test_no_parser_no_judgement(self):
        self.assertFalse([r for r in st.judge(dict(HEALTHY, guard_policy={})) if r["id"] == "guard_policy"])


class SenseLogTest(unittest.TestCase):
    def test_reads_only_what_is_new(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import probe as pr
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "senses.log"
            log.write_text('sense power: {"ok": false, "detail": "old"}\n')
            with mock.patch.object(pr, "SENSES_LOG", str(log)):
                first = pr.sense_errors(-1)
                self.assertEqual(first["errors"]["power"]["count"], 1)
                with log.open("a") as f:
                    f.write('sense wifi: LookupError: lynx-status schema is 3, expected 2\nNOOBIA P1 wifi x | y\n')
                second = pr.sense_errors(first["size"])
                self.assertEqual(list(second["errors"]), ["wifi"])          # power was before the offset
                self.assertIn("schema is 3", second["errors"]["wifi"]["last"])
                log.write_text("")                                          # rotated: smaller than offset
                self.assertEqual(pr.sense_errors(second["size"])["errors"], {})


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        st.HISTORY = Path(self.tmp.name) / "history.db"

    def tearDown(self):
        self.tmp.cleanup()

    def run_with(self, probe_result, alert=()):
        args = mock.Mock(json=True, alert=list(alert))
        with mock.patch.object(st, "probe", side_effect=probe_result) if isinstance(probe_result, Exception) \
                else mock.patch.object(st, "probe", return_value=probe_result), \
                mock.patch.object(st, "proxy_ok", return_value=True), \
                mock.patch.object(st, "alert") as sent, \
                mock.patch("builtins.print") as printed:
            code = st.cmd_run(args)
        return code, json.loads(printed.call_args[0][0]), sent

    def test_alert_only_when_an_assertion_turns_to_fail(self):
        code, out, sent = self.run_with(copy.deepcopy(HEALTHY), ["Gwyn"])
        self.assertEqual((code, out["overall"]), (0, "pass"))
        sent.assert_not_called()
        code, out, sent = self.run_with(RuntimeError("probe exit 255"), ["Gwyn"])
        self.assertEqual((code, out["newly_failing"]), (1, ["reachable"]))
        sent.assert_called_once()
        code, out, sent = self.run_with(RuntimeError("probe exit 255"), ["Gwyn"])
        sent.assert_not_called()  # still failing: no repeat alert
        with mock.patch("builtins.print") as printed:
            st.cmd_status(mock.Mock(json=True))
        view = json.loads(printed.call_args[0][0])
        self.assertEqual((view["runs"], view["overall"]), (3, "fail"))


if __name__ == "__main__":
    unittest.main()
