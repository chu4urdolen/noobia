import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wifi_prefer as wp  # noqa: E402

CFG = {"prefer": ["MTEL-4064", "Noobia"], "fallback": ["M-Tel_1F6C"],
       "min_signal": 40, "confirm_scans": 3, "interval_s": 60, "backoff_s": 600}


class FakeBackend:
    def __init__(self, ssid, seen, ok=True):
        self.ssid, self.seen, self.ok, self.switches = ssid, seen, ok, []

    def current(self):
        return self.ssid

    def scan(self):
        return dict(self.seen)

    def switch(self, ssid):
        self.switches.append(ssid)
        if self.ok:
            self.ssid = ssid
        return self.ok, "fake"


class WatcherTest(unittest.TestCase):
    def test_on_preferred_does_nothing(self):
        for ssid in ("MTEL-4064", "Noobia"):
            b = FakeBackend(ssid, {"MTEL-4064": 90})
            self.assertEqual(wp.Watcher(b, CFG).step()["action"], "none")
            self.assertEqual(b.switches, [])

    def test_returns_after_confirmed_scans(self):
        b = FakeBackend("M-Tel_1F6C", {"MTEL-4064": 80, "Noobia": 60})
        w = wp.Watcher(b, CFG, now=lambda: 0)
        self.assertEqual([w.step()["action"] for _ in range(3)], ["wait", "wait", "switched"])
        self.assertEqual(b.switches, ["MTEL-4064"])

    def test_weak_or_absent_preferred_resets_streak(self):
        b = FakeBackend("M-Tel_1F6C", {"MTEL-4064": 80})
        w = wp.Watcher(b, CFG, now=lambda: 0)
        w.step(); w.step()
        b.seen = {"MTEL-4064": 20}
        self.assertEqual(w.step()["action"], "wait")
        self.assertEqual(w.streak, 0)
        self.assertEqual(b.switches, [])

    def test_falls_to_noobia_when_4064_weak(self):
        b = FakeBackend("M-Tel_1F6C", {"MTEL-4064": 30, "Noobia": 70})
        w = wp.Watcher(b, CFG, now=lambda: 0)
        for _ in range(3):
            r = w.step()
        self.assertEqual(r["target"], "Noobia")

    def test_failure_backs_off(self):
        t = [0]
        b = FakeBackend("M-Tel_1F6C", {"MTEL-4064": 80}, ok=False)
        w = wp.Watcher(b, CFG, now=lambda: t[0])
        for _ in range(3):
            r = w.step()
        self.assertEqual(r["action"], "failed")
        for _ in range(5):
            w.step()
        self.assertEqual(len(b.switches), 1)
        t[0] = 601
        for _ in range(3):
            w.step()
        self.assertEqual(len(b.switches), 2)

    def test_disconnected_is_left_to_the_stack(self):
        b = FakeBackend(None, {"MTEL-4064": 90})
        self.assertEqual(wp.Watcher(b, CFG).step()["action"], "none")


class NMParseTest(unittest.TestCase):
    def test_split_escaped(self):
        self.assertEqual(wp.split_nmcli(r"Noobia:90\:91:70"), ["Noobia", "90:91", "70"])

    def test_scan_keeps_best_signal(self):
        out = "MTEL-4064:70\nMTEL-4064:85\n:40\nM-Tel_1F6C:60\n"
        nm = wp.NM("wlx0", run=lambda cmd, timeout=30: (0, out))
        self.assertEqual(nm.scan(), {"MTEL-4064": 85, "M-Tel_1F6C": 60})


class WPAParseTest(unittest.TestCase):
    def test_scan_results_to_percent(self):
        out = ("bssid / frequency / signal level / flags / ssid\n"
               "18:d2:76:d6:40:64\t2437\t-55\t[WPA2-PSK-CCMP][ESS]\tMTEL-4064\n"
               "48:ad:08:d8:1f:75\t2412\t-80\t[WPA2-PSK-CCMP][ESS]\tM-Tel_1F6C\n")
        w = wp.WPA("wlan0", run=lambda cmd, timeout=15: (0, out))
        wp.time.sleep, real = (lambda s: None), wp.time.sleep
        try:
            self.assertEqual(w.scan(), {"MTEL-4064": 90, "M-Tel_1F6C": 40})
        finally:
            wp.time.sleep = real

    def test_switch_reenables_fallback_even_on_failure(self):
        calls = []

        def run(cmd, timeout=15):
            calls.append(cmd[-2:] if len(cmd) > 2 else cmd)
            if cmd[-1] == "list_networks":
                return 0, "network id / ssid / bssid / flags\n0\tNoobia\tany\t\n1\tMTEL-4064\tany\t\n2\tM-Tel_1F6C\tany\t[CURRENT]\n"
            if cmd[-1] == "status":
                return 0, "wpa_state=COMPLETED\nssid=M-Tel_1F6C\n"
            return 0, ""
        w = wp.WPA("wlan0", run=run)
        wp.time.sleep, real = (lambda s: None), wp.time.sleep
        try:
            ok, _ = w.switch("MTEL-4064", ["M-Tel_1F6C"])
        finally:
            wp.time.sleep = real
        self.assertFalse(ok)
        self.assertIn(["disable_network", "2"], calls)
        self.assertIn(["enable_network", "2"], calls)


class WPAHealTest(unittest.TestCase):
    def test_heal_reenables_disabled_fallback(self):
        calls = []

        def run(cmd, timeout=15):
            calls.append(cmd[-2:])
            if cmd[-1] == "list_networks":
                return 0, "network id / ssid / bssid / flags\n0\tNoobia\tany\t[CURRENT]\n2\tM-Tel_1F6C\tany\t[DISABLED]\n"
            return 0, ""
        w = wp.WPA("wlan0", run=run, client_dir="/run/wpa_supplicant")
        self.assertEqual(w.heal(["M-Tel_1F6C"]), ["M-Tel_1F6C"])
        self.assertIn(["enable_network", "2"], calls)
        self.assertIn("-s", w.base)

    def test_switch_reenables_when_interrupted(self):
        calls = []

        def run(cmd, timeout=15):
            calls.append(cmd[-2:])
            if cmd[-1] == "list_networks":
                return 0, "network id / ssid / bssid / flags\n1\tMTEL-4064\tany\t\n2\tM-Tel_1F6C\tany\t[CURRENT]\n"
            if cmd[-1] == "reassociate":
                raise KeyboardInterrupt
            return 0, ""
        w = wp.WPA("wlan0", run=run)
        with self.assertRaises(KeyboardInterrupt):
            w.switch("MTEL-4064", ["M-Tel_1F6C"])
        self.assertIn(["enable_network", "2"], calls)


class OrderFileTest(unittest.TestCase):
    def test_shipped_order(self):
        cfg = wp.load_order()
        self.assertEqual(cfg["prefer"][0], "MTEL-4064")
        self.assertEqual(cfg["fallback"], ["M-Tel_1F6C"])


if __name__ == "__main__":
    unittest.main()
