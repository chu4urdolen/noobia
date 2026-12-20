#!/usr/bin/env python3
"""Unit tests for PLACEMENT.md C1-C6 generic Linux senses."""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from common.autonomy.senses.inspiration import InspirationSense
from common.autonomy.senses.netwatch import NetwatchSense, read_default_route, read_dns_servers
from common.autonomy.senses.network import NetworkSense, read_arp_table
from common.autonomy.senses.nexus import NexusSense
from common.autonomy.senses.security import SecuritySense, listening_tcp_ports
from common.autonomy.senses.solitude import SolitudeSense
from common.autonomy.senses.telepathy import TelepathySense


class C1C6SensesTest(unittest.TestCase):
    def test_c1_nexus_hysteresis_and_recovery(self):
        up = [True]
        s = NexusSense(host="10.0.0.1", port=8080, probe_fn=lambda h, p: up[0], fail_threshold=2)
        ev, st = s.detect({}, s.observe(), 100.0)
        self.assertEqual(ev, [])  # baseline
        up[0] = False
        ev, st = s.detect(st, s.observe(), 110.0)
        self.assertEqual(ev, [])  # 1st failure: hysteresis holds
        ev, st = s.detect(st, s.observe(), 120.0)
        self.assertEqual([e.event for e in ev], ["unreachable"])
        up[0] = True
        ev, st = s.detect(st, s.observe(), 130.0)
        self.assertEqual([e.event for e in ev], ["reachable"])

    def test_c2_network_arp_and_transitions(self):
        with tempfile.TemporaryDirectory() as d:
            arp = Path(d) / "arp"
            arp.write_text(
                "IP address       HW type     Flags       HW address            Mask     Device\n"
                "192.168.100.106  0x1         0x2         aa:bb:cc:dd:ee:01     *        wlan0\n"
                "192.168.100.99   0x1         0x0         00:00:00:00:00:00     *        wlan0\n"
            )
            parsed = read_arp_table(str(arp))
            self.assertEqual(list(parsed.keys()), ["192.168.100.106"])
        cur = [{"192.168.100.106": {"mac": "aa:bb", "iface": "eth0"}}]
        s = NetworkSense(arp_reader=lambda: cur[0], known_names={"192.168.100.107": "Lynx"})
        ev, st = s.detect({}, s.observe(), 100.0)
        self.assertEqual(ev, [])
        cur[0] = {"192.168.100.106": {"mac": "aa:bb", "iface": "eth0"},
                  "192.168.100.107": {"mac": "cc:dd", "iface": "eth0"}}
        ev, st = s.detect(st, s.observe(), 110.0)
        self.assertEqual([e.event for e in ev], ["peer.appeared"])
        self.assertIn("Lynx", ev[0].text)

    def test_c3_netwatch_route_dns_and_optional_wifi(self):
        with tempfile.TemporaryDirectory() as d:
            route = Path(d) / "route"
            route.write_text("Iface\tDestination\tGateway\tFlags\neth0\t00000000\t0164A8C0\t0003\n")
            self.assertEqual(read_default_route(str(route)), ("eth0", "192.168.100.1"))
            resolv = Path(d) / "resolv.conf"
            resolv.write_text("# comment\nnameserver 1.1.1.1\nnameserver 9.9.9.9\n")
            self.assertEqual(read_dns_servers(str(resolv)), ["1.1.1.1", "9.9.9.9"])
        rt = [("eth0", "192.168.100.1")]
        dns = [["1.1.1.1"]]
        s = NetwatchSense(route_reader=lambda: rt[0], dns_reader=lambda: dns[0], ssid_reader=lambda i: None)
        ev, st = s.detect({}, s.observe(), 100.0)
        self.assertEqual(ev, [])
        dns[0] = ["9.9.9.9"]
        ev, st = s.detect(st, s.observe(), 110.0)
        self.assertEqual([e.event for e in ev], ["dns.changed"])

    def test_c4_telepathy_transitions(self):
        alive = {"Iris": True, "Argus": False}
        s = TelepathySense(self_name="Lynx", peers={"Iris": ("10.0.0.2", 22), "Argus": ("10.0.0.3", 22)},
                           probe_fn=lambda ip, port: alive["Iris" if ip.endswith(".2") else "Argus"])
        ev, st = s.detect({}, s.observe(), 100.0)
        self.assertEqual(ev, [])
        alive["Argus"] = True
        ev, st = s.detect(st, s.observe(), 110.0)
        self.assertEqual([(e.event, e.fields["noob"]) for e in ev], [("noob.online", "Argus")])

    def test_c5_security_integrity_and_ports(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "watched.conf"
            f.write_text("v1\n")
            tcp = Path(d) / "tcp"
            tcp.write_text("sl local_address rem_address st\n0: 00000000:0016 00000000:0000 0A\n")
            self.assertEqual(listening_tcp_ports(str(tcp)), [22])
            ports = [[22]]
            s = SecuritySense(watched_files=[str(f)], allowed_ports=[22], port_reader=lambda: ports[0])
            ev, st = s.detect({}, s.observe(), 100.0)
            self.assertEqual(ev, [])
            f.write_text("v2\n")
            ports[0] = [22, 4444]
            ev, st = s.detect(st, s.observe(), 110.0)
            self.assertEqual([e.event for e in ev], ["integrity.changed", "port.opened"])

    def test_c6_solitude_and_inspiration_respect_power_saving(self):
        with tempfile.TemporaryDirectory() as d:
            act = Path(d) / "thought.txt"
            act.write_text("hi\n")
            pm = Path(d) / "power-mode"
            pm.write_text("saving\n")
            sol = SolitudeSense(activity_path=act, power_mode_path=pm, quiet_after_s=10.0, message="Quiet.")
            ev, _ = sol.detect({}, {"saving": True, "quiet_s": 500.0}, 100.0)
            self.assertEqual(ev, [])
            ev, _ = sol.detect({}, {"saving": False, "quiet_s": 500.0}, 100.0)
            self.assertEqual([e.event for e in ev], ["quiet"])
            insp = InspirationSense(prompts=["Draw a star.", "Write a melody."], power_mode_path=pm)
            ev, st = insp.detect({}, {"saving": True}, 100.0)
            self.assertEqual(ev, [])
            ev, st = insp.detect({}, {"saving": False}, 100.0)
            self.assertEqual(ev[0].text, "Draw a star.")
            ev2, st = insp.detect(st, {"saving": False}, 200.0)
            self.assertEqual(ev2[0].text, "Write a melody.")


if __name__ == "__main__":
    unittest.main()
