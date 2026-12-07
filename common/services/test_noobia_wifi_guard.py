import json
import os
import tempfile
import unittest
import noobia_wifi_guard as g

SCAN = """BSS 90:91:64:21:0f:3d(on wlx20e017103ffb)
\tlast seen: 100 ms ago
\tSSID: Noobia
BSS 48:ad:08:d8:1f:75(on wlx20e017103ffb)
\tSSID: M-Tel_1F6C
"""


LYNX, ARGUS = "ac:c0:48:6d:f1:fb", "2c:cf:67:cf:bb:cf"
NEIGH = f"192.168.100.107 lladdr {LYNX} REACHABLE\n192.168.100.105 lladdr {ARGUS} STALE\n192.168.100.108 FAILED\n"
BOOK = json.dumps({"inhabitants": [{"ip": f"192.168.100.{n}"} for n in (105, 106, 107, 108)] + [{"ip": None}],
                   "machines": [{"ip": "192.168.100.1"}, {"ip": "10.0.0.5"}]})


class World:
    """A pretend Nexus: which profiles can connect, what is in the air."""
    def __init__(self):
        self.conn = {g.LAN: g.CLIENT, g.UP: g.MTEL}
        self.can = {g.CLIENT, g.AP, g.MTEL, g.BACKUP}
        self.net = {g.MTEL, g.BACKUP}
        self.net_of = {g.MTEL: "192.168.8.100", g.BACKUP: "192.168.100.7"}
        self.router, self.scan_ok, self.off, self.t = True, True, False, 0.0
        self.ips = {g.LAN_IP}
        self.neigh, self.nat = NEIGH, set()
        self.dir = tempfile.TemporaryDirectory()
        os.mkdir(os.path.join(self.dir.name, "d"))
        self.conf = os.path.join(self.dir.name, "d", "hosts.conf")

    def run(self, *c, timeout=0):
        if c[:2] == ("nmcli", "-g"):
            p = self.conn.get(c[-1], "")
            return 0, f"100 (connected)\n{p}\n" if p else "30 (disconnected)\n\n"
        if c[:2] == ("nmcli", "--wait"):
            prof, dev = c[5], c[7]
            ok = prof in self.can
            self.conn[dev] = prof if ok else ""
            return (0 if ok else 4), ""
        if c[:3] == ("nmcli", "connection", "down"):
            self.conn[g.UP] = ""
            return 0, ""
        if c[:3] == ("ip", "-4", "-o") and c[-1] == g.UP:
            return 0, f" {self.net_of.get(self.conn[g.UP], '')}/24"
        if c[:3] == ("ip", "-4", "-o"):
            return 0, "".join(f" {i}/24" for i in self.ips)
        if c[:2] == ("ip", "addr"):
            ip = c[3].split("/")[0]
            (self.ips.add if c[2] == "add" else self.ips.discard)(ip)
            return 0, ""
        if c[0] == "iptables":
            rule = c[5:]
            if c[4] == "-C":
                return (0 if rule in self.nat else 1), ""
            (self.nat.add if c[4] == "-A" else self.nat.remove)(rule)
            return 0, ""
        if c[0] == "python3":
            return 0, BOOK
        if c[:3] == ("ip", "-4", "neigh"):
            return 0, self.neigh
        if c[0] == "cat":
            return 0, "40:a5:ef:5f:66:f1\n"
        if c[0] == "iw" and "scan" in c:
            return (0, SCAN if self.router else "") if self.scan_ok else (1, "")
        if c[0] == "ping":
            return (0 if self.conn.get(c[2]) in self.net else 1), ""
        return 0, ""

    def guard(self):
        return g.Guard(run=self.run, now=lambda: self.t, off=lambda: self.off,
                       hosts_conf=self.conf)

    def router_dies(self):
        self.router = False
        self.can.discard(g.CLIENT)
        self.conn[g.LAN] = ""


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.g = self.w.guard()
        self.addCleanup(setattr, g, "log", g.log)
        # Most tests describe the router on 1F6C with MTEL standing by.
        self.addCleanup(setattr, g, "STANDBY", g.STANDBY)
        g.STANDBY = g.MTEL
        g.log = lambda text: None

    def steps(self, n):
        for _ in range(n):
            self.g.step()

    def test_scan_ignores_own_ap_and_old_entries(self):
        self.assertEqual(g.foreign_aps(SCAN, "Noobia", "x"), ["90:91:64:21:0f:3d"])
        self.assertEqual(g.foreign_aps(SCAN, "Noobia", "90:91:64:21:0F:3D"), [])
        self.assertEqual(g.foreign_aps(SCAN.replace("100 ms", "99999 ms"), "Noobia", "x"), [])

    def test_healthy_changes_nothing(self):
        before = dict(self.w.conn)
        self.steps(5)
        self.assertEqual(self.w.conn, before)

    def test_addresses_come_from_the_contact_book(self):
        self.steps(1)
        with open(self.w.conf) as f:
            conf = f.read()
        self.assertIn(f"dhcp-host={LYNX},192.168.100.107\n", conf)
        self.assertIn(f"dhcp-host={ARGUS},192.168.100.105\n", conf)
        self.assertEqual(conf.count("dhcp-host="), 2)   # not Nexus, gateway, or unseen Rose

    def test_offline_noob_keeps_address_and_relay_mac_is_ignored(self):
        ips = ["192.168.100.105", "192.168.100.107"]
        old = f"dhcp-host={LYNX},192.168.100.107\ndhcp-host={ARGUS},192.168.100.109\n"
        self.assertEqual(g.reservations(ips, "", old), {"192.168.100.107": LYNX})
        relay = "".join(f"{ip} lladdr 90:91:64:21:0f:3d REACHABLE\n" for ip in ips)
        self.assertEqual(g.reservations(ips, relay, old), {"192.168.100.107": LYNX})

    def test_router_dies_and_returns(self):
        self.w.router_dies()
        self.steps(g.FALL_CYCLES - 1)
        self.assertNotEqual(self.w.conn[g.LAN], g.AP)
        self.steps(1)
        self.assertEqual(self.w.conn, {g.LAN: g.AP, g.UP: g.MTEL})
        self.assertIn(g.GATEWAY, self.w.ips)
        self.assertEqual(len(self.w.nat), 2)
        self.w.router = True
        self.w.can.add(g.CLIENT)
        self.steps(g.SCAN_EVERY + g.RETURN_SIGHTS)
        self.assertEqual(self.w.conn[g.LAN], g.CLIENT)
        self.assertNotIn(g.GATEWAY, self.w.ips)
        self.assertEqual(self.w.nat, set())

    def test_no_ap_while_router_beacons_or_unknown_or_switched_off(self):
        for field, value in (("router", True), ("scan_ok", False), ("off", True)):
            with self.subTest(field):
                self.w = World()
                self.g = self.w.guard()
                self.w.router_dies()
                setattr(self.w, field, value)
                self.steps(10)
                self.assertNotEqual(self.w.conn[g.LAN], g.AP)

    def test_mtel_down_uses_1f6c_then_returns_to_mtel(self):
        self.w.router_dies()
        self.steps(g.FALL_CYCLES)
        self.w.net.discard(g.MTEL)
        self.steps(g.UPLINK_BAD)
        self.assertEqual(self.w.conn[g.UP], g.BACKUP)
        self.assertNotIn(g.GATEWAY, self.w.ips)
        self.w.t += g.MTEL_RETRY
        self.steps(1)
        self.assertEqual(self.w.conn[g.UP], g.BACKUP)
        self.w.net.add(g.MTEL)
        self.w.t += g.MTEL_RETRY
        self.steps(1)
        self.assertEqual(self.w.conn[g.UP], g.MTEL)
        self.assertIn(g.GATEWAY, self.w.ips)

    def test_return_while_on_1f6c_puts_uplink_back_on_mtel(self):
        self.w.router_dies()
        self.w.net.discard(g.MTEL)
        self.steps(g.FALL_CYCLES + g.UPLINK_BAD)
        self.assertEqual(self.w.conn[g.UP], g.BACKUP)
        self.w.router = True
        self.w.can.add(g.CLIENT)
        self.steps(g.SCAN_EVERY + g.RETURN_SIGHTS)
        self.assertEqual(self.w.conn, {g.LAN: g.CLIENT, g.UP: g.MTEL})

    def test_after_the_move_1f6c_stands_by_and_mtel_is_first_as_ap(self):
        g.STANDBY = g.BACKUP
        self.w.net_of[g.MTEL] = "192.168.100.150"
        self.steps(1)
        self.assertEqual(self.w.conn[g.UP], g.BACKUP)
        self.w.router_dies()
        self.steps(g.FALL_CYCLES)
        self.assertEqual(self.w.conn, {g.LAN: g.AP, g.UP: g.MTEL})
        self.assertNotIn(g.GATEWAY, self.w.ips)   # the real .1 is MTEL's
        self.w.router = True
        self.w.can.add(g.CLIENT)
        self.steps(g.SCAN_EVERY + g.RETURN_SIGHTS)
        self.assertEqual(self.w.conn, {g.LAN: g.CLIENT, g.UP: g.BACKUP})


if __name__ == "__main__":
    unittest.main()
