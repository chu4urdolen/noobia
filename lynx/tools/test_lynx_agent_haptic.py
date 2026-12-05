"""Haptic pulse always sends STOP and verifies the inactive state."""

import unittest

from lynx_agent_haptic import COMMANDS, pulse, ready_status


class HapticAgentTest(unittest.TestCase):
    def test_pulse_stops_and_checks_same_boot(self):
        calls = []
        status = iter((0, 0))
        def call(command):
            calls.append(command)
            return next(status) if command == COMMANDS["status"] else 1
        result = pulse(call, lambda: {"boot_id": "boot"}, lambda _: None)
        self.assertEqual(calls, [COMMANDS["status"], COMMANDS["pulse"],
                                 COMMANDS["stop"], COMMANDS["status"]])
        self.assertTrue(result["off_verified"])

    def test_failure_after_set_still_stops(self):
        calls = []
        def call(command):
            calls.append(command)
            if command == COMMANDS["status"]:
                return 0
            if command == COMMANDS["pulse"]:
                return 1
            return 0
        with self.assertRaises(RuntimeError):
            pulse(call, lambda: {"boot_id": "boot"},
                  lambda _: (_ for _ in ()).throw(RuntimeError("interrupted")))
        self.assertEqual(calls[-1], COMMANDS["stop"])

    def test_waits_for_noobd_then_pulses_once(self):
        calls, sleeps = [], []
        state = {"misses": 3}

        def call(cmd):
            if state["misses"]:
                state["misses"] -= 1
                raise FileNotFoundError("no socket yet")
            calls.append(cmd)
            return 1 if cmd == COMMANDS["pulse"] else 0

        out = pulse(call, lambda: {"boot_id": "b"}, sleeps.append)
        self.assertTrue(out["ok"])
        self.assertEqual(calls.count(COMMANDS["pulse"]), 1)
        self.assertEqual(sleeps.count(0.25), 3)

    def test_gives_up_after_wait_and_never_pulses(self):
        sent = []
        now = [0.0]

        def call(cmd):
            sent.append(cmd)
            raise RuntimeError("haptic NRP call failed")

        def sleep(s):
            now[0] += s

        with self.assertRaises(RuntimeError):
            ready_status(call, sleep, clock=lambda: now[0], wait=5.0)
        self.assertNotIn(COMMANDS["pulse"], sent)
        self.assertLessEqual(now[0], 5.25)


if __name__ == "__main__":
    unittest.main()
