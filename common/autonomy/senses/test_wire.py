"""Wire sense and boot-clock recorder: silence, the one probe, drift, boot offset, uplink."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("NOOBIA", str(ROOT))
from common.autonomy.senses import boot_clock, wire  # noqa: E402

NOW = 1797030000.0


class WireTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.boot = self.dir / "boot_id"
        self.boot.write_text("fa6b0391-5326-46eb-96b2-72544e95c4cf\n")
        self.presence = self.dir / "presence.json"
        self.config = {"boot_id_file": str(self.boot), "presence": str(self.presence),
                       "nexus": {"host": "192.168.100.106", "port": 112, "timeout_s": 3, "silent_after_s": 120},
                       "drift_warn_s": 2.0, "errors_warn": 50, "boot_clock": str(self.dir / "boot_clock.json"),
                       "log": str(self.dir / "log.jsonl"), "state": str(self.dir / "state.json"), "pause_temp_c": 80}
        self.now, self.synced, self.probes = NOW, True, []
        self.link = {"oper": "up", "carrier": 1, "errors": 0, "signal_dbm": -29.0}
        self.route, self.uptime = "wlan0", 600.0
        self.push(age=5, drift=0.2)

    def push(self, age, drift):
        """Nexus wrote the file `age` s ago by our clock; its heartbeat is `drift` s behind our clock."""
        written = self.now - age
        self.presence.write_text(json.dumps({"heartbeat": written - drift}))
        os.utime(self.presence, (written, written))

    def look(self, dry_run=False):
        def fake_probe(host, port, timeout):
            self.probes.append((host, port))
            return self.answer
        self.answer = getattr(self, "answer", "ok")
        result, code = wire.run(self.config, dry_run=dry_run, now_fn=lambda: self.now,
                                synced_fn=lambda: self.synced, temp_fn=lambda: 45.0, probe_fn=fake_probe,
                                iface_fn=lambda name: dict(self.link), route_fn=lambda: self.route,
                                uptime_fn=lambda: self.uptime)
        self.assertEqual(code, 0, result)
        return [line.split()[3] for line in result["emitted"]], result["emitted"]

    def test_healthy_link_sends_nothing_and_logs_nothing_noticed(self):
        self.assertEqual(self.look()[0], [])
        self.assertEqual(self.probes, [])                      # passive: no packet while Nexus speaks
        row = json.loads(Path(self.config["log"]).read_text().splitlines()[-1])
        self.assertEqual((row["noticed"], row["observed"]["drift_s"]), ("nothing", 0.2))

    def test_silence_triggers_one_probe_and_one_event(self):
        self.push(age=300, drift=0.2)
        self.answer = "ConnectionRefusedError"
        events, lines = self.look()
        self.assertEqual(events, ["nexus.silent"])
        self.assertIn("probe=ConnectionRefusedError", lines[0])
        self.assertEqual(len(self.probes), 1)
        self.assertEqual(self.look()[0], [])                   # still silent: no repeat event
        self.push(age=5, drift=0.2)
        self.assertEqual(self.look()[0], ["nexus.back"])

    def test_drift_only_when_synced_and_nexus_speaks(self):
        self.push(age=5, drift=7.5)
        self.synced = False
        self.assertEqual(self.look()[0], [])
        self.synced = True
        events, lines = self.look()
        self.assertEqual(events, ["clock.drift"])
        self.assertIn("drift_s=7.5", lines[0])
        self.push(age=5, drift=0.1)
        self.assertEqual(self.look()[0], ["clock.agrees"])

    def test_boot_offset_and_dark_time_once_per_boot(self):
        saved = NOW - 600 - 23 * 3600                            # went dark 23 h before this boot
        told_boot = saved + 2                                   # systemd set the clock to the saved one
        json.dump({"boot": "fa6b0391", "realtime": told_boot + 3.0, "uptime": 3.0, "saved_clock": saved},
                  open(self.config["boot_clock"], "w"))
        self.synced = False
        self.assertNotIn("clock.boot", self.look()[0])          # waits for NTP
        self.synced = True
        events, lines = self.look()
        self.assertEqual(events, ["clock.boot"])
        self.assertIn("offset_s=82798.0", lines[0])
        self.assertIn("dark_s=82800", lines[0])
        self.assertEqual(self.look()[0], [])                   # once per boot

    def test_saved_clock_touched_after_boot_is_not_reported_as_dark_time(self):
        json.dump({"boot": "fa6b0391", "realtime": NOW - 597.0, "uptime": 3.0, "saved_clock": NOW - 10},
                  open(self.config["boot_clock"], "w"))
        events, lines = self.look()
        self.assertEqual(events, ["clock.boot"])
        self.assertNotIn("dark_s", lines[0])
        self.assertIn("offset_s=0.0", lines[0])

    def test_boot_record_from_another_boot_is_ignored(self):
        json.dump({"boot": "0ldb00t0", "realtime": NOW, "uptime": 3.0, "saved_clock": NOW},
                  open(self.config["boot_clock"], "w"))
        self.assertEqual(self.look()[0], [])

    def test_uplink_down_up_errors_and_weak_signal(self):
        self.look()
        self.link.update(oper="down", carrier=0)
        self.assertEqual(self.look()[0], ["uplink.down"])
        self.link.update(oper="up", carrier=1)
        self.assertEqual(self.look()[0], ["uplink.up"])
        self.link["errors"] = 80
        self.assertEqual(self.look()[0], ["uplink.errors"])
        self.link["signal_dbm"] = -80.0
        self.assertEqual(self.look()[0], ["uplink.weak"])
        self.link["signal_dbm"] = -72.0                          # inside the hysteresis: still weak
        self.assertEqual(self.look()[0], [])
        self.link["signal_dbm"] = -60.0
        self.assertEqual(self.look()[0], ["uplink.strong"])

    def test_no_default_route_once(self):
        self.route = None
        self.assertEqual(self.look()[0], ["uplink.no_route"])
        self.assertEqual(self.look()[0], [])

    def test_real_parsers(self):
        route = self.dir / "route"
        route.write_text("Iface\tDestination\tGateway\nwlan0\t0064A8C0\t00000000\nwlan0\t00000000\t0164A8C0\n")
        self.assertEqual(wire.default_iface(str(route)), "wlan0")
        net = self.dir / "net" / "wlan0" / "statistics"
        net.mkdir(parents=True)
        (net.parent / "operstate").write_text("up\n"); (net.parent / "carrier").write_text("1\n")
        (net / "rx_errors").write_text("2\n"); (net / "tx_errors").write_text("1\n")
        wl = self.dir / "wireless"
        wl.write_text("Inter-| sta-|   Quality\n face | tus | link level noise\n"
                      " wlan0: 0000   70.  -29.  -256        0      0      0      3      0        0\n")
        self.assertEqual(wire.iface_state("wlan0", str(self.dir / "net"), str(wl)),
                         {"oper": "up", "carrier": 1, "errors": 3, "signal_dbm": -29.0})

    def test_probe_is_one_bounded_connect(self):
        self.assertNotEqual(wire.probe("127.0.0.1", 9, 0.5), "")   # discard port: refused or ok, never hangs

    def test_boot_clock_record(self):
        saved = self.dir / "clock"; saved.write_text("")
        os.utime(saved, (NOW - 100, NOW - 100))
        record = boot_clock.snapshot(str(saved), str(self.boot), now=lambda: NOW, uptime=lambda: 4.2)
        self.assertEqual(record, {"boot": "fa6b0391", "realtime": NOW, "uptime": 4.2, "saved_clock": NOW - 100})
        out = self.dir / "w" / "boot_clock.json"
        boot_clock.write(out, record)
        self.assertEqual(json.loads(out.read_text())["boot"], "fa6b0391")
        self.assertEqual(oct(out.stat().st_mode & 0o777), "0o600")

    def test_argus_config_is_valid(self):
        config = json.loads((ROOT / "argus/watcher/wire.json").read_text())
        self.assertTrue({"presence", "nexus", "boot_clock", "log", "state"} <= config.keys())
        self.assertEqual(config["nexus"]["host"], "192.168.100.106")


if __name__ == "__main__":
    unittest.main()
