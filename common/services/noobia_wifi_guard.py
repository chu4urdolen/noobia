#!/usr/bin/env python3
"""Noobia Wi-Fi guard: keep Nexus on Noobia, and be Noobia when the router is gone.

Normal:   LAN adapter is a client of the Noobia router (192.168.100.106).
          The router repeats one of our two internet sources (UPSTREAM); the
          uplink adapter stands by on the other one. NetworkManager route
          metrics choose between them; MTEL-4064 is the main one.
Fallback: the Noobia router stopped beaconing. The LAN adapter becomes the
          Noobia AP (same name, password and subnet) and Nexus also answers as
          the gateway 192.168.100.1. Internet: MTEL-4064, otherwise M-Tel_1F6C,
          both on the uplink adapter.
Return:   the router's beacon is seen again, so Nexus becomes a client again.

Addresses: everyone keeps their own. Nexus stays 192.168.100.106; while the
router is healthy the guard pairs each contact-book address with the hardware
address seen on the network, and the fallback AP's DHCP hands out those pairs.

Profiles come from noobia_ap_setup.sh. Switch the fallback off with
`touch /noobia/config/noobia-ap-off`. Output goes to the journal.
"""
import json
import os
import re
import subprocess
import time

ROOT = os.environ.get("NOOBIA", "/noobia")
LAN, UP = "wlx40a5ef5f66f1", "wlx20e017103ffb"
SSID, LAN_IP, GATEWAY = "Noobia", "192.168.100.106", "192.168.100.1"
CLIENT, AP = "Noobia MT7612U", "Noobia fallback AP"
MTEL, BACKUP = "MTEL-4064", "Noobia fallback uplink 1F6C"
OFF_SWITCH = os.path.join(ROOT, "config", "noobia-ap-off")
# Which source the Noobia router repeats: "M-Tel_1F6C" or "MTEL-4064".
UPSTREAM = "MTEL-4064"
STANDBY = MTEL if UPSTREAM == "M-Tel_1F6C" else BACKUP
HOSTS_CONF = "/etc/NetworkManager/dnsmasq-shared.d/noobia-hosts.conf"
CONTACT_BOOK = os.path.join(ROOT, "common", "tools", "contact_book.py")
INTERVAL = int(os.environ.get("NOOBIA_WIFI_GUARD_INTERVAL", "15"))
HEARTBEAT = 20      # cycles between repeated outage lines
FALL_CYCLES = 3     # failed reconnects before Nexus may become the AP
SCAN_EVERY = 4      # cycles between scans as AP; a scan stalls the uplink for seconds
RETURN_SIGHTS = 2   # sightings of the router in a row before handing back
UPLINK_BAD = 3      # cycles without internet before changing uplink
MTEL_RETRY = 600    # seconds on 1F6C before trying MTEL again


def log(text):
    print(f"[noobia-wifi-guard] {text}", flush=True)


def run(*cmd, timeout=45):
    """(exit code, stdout); never raises for a failing, slow or missing command."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, errors="replace")
        return p.returncode, p.stdout
    except (subprocess.TimeoutExpired, OSError):
        return 124, ""


def foreign_aps(scan, ssid, own_mac, max_age_ms=20000):
    """BSSIDs in `iw scan` output that beacon `ssid` and are not our own AP."""
    found = []
    for block in re.split(r"^BSS ", scan, flags=re.M)[1:]:
        mac = block[:17].lower()
        name = re.search(r"^\s*SSID: (.*)$", block, re.M)
        age = re.search(r"last seen: (\d+) ms ago", block)
        if (name and name.group(1).strip() == ssid and mac != own_mac.lower()
                and not (age and int(age.group(1)) > max_age_ms)):
            found.append(mac)
    return found


def book_ips(book_json):
    """Noob addresses on the Noobia LAN from `contact-book --json`."""
    book = json.loads(book_json)
    rows = book.get("inhabitants", []) + book.get("machines", [])
    ips = {str(r.get("ip") or "") for r in rows}
    return sorted(i for i in ips - {LAN_IP, GATEWAY} if re.fullmatch(r"192\.168\.100\.\d{1,3}", i))


def reservations(ips, neigh, old_conf):
    """{ip: mac}: the live hardware address, or the last one known. Addresses
    no longer in the book are dropped; a MAC answering for several IPs is a
    relay, not a Noob, so it is ignored."""
    live = dict(re.findall(r"^(\S+) .*?lladdr ([0-9a-f:]{17})", neigh, re.M))
    known = {ip: mac for mac, ip in re.findall(r"^dhcp-host=([0-9a-f:]{17}),(\S+)$", old_conf, re.M)}
    macs = [mac for ip, mac in live.items() if ":" not in ip]
    pairs = {}
    for ip in ips:
        mac = live.get(ip) if macs.count(live.get(ip)) == 1 else None
        if mac or ip in known:
            pairs[ip] = mac or known[ip]
    return pairs


class Guard:
    def __init__(self, run=run, now=time.monotonic, off=lambda: os.path.exists(OFF_SWITCH),
                 hosts_conf=HOSTS_CONF):
        self.hosts_conf, self.learn_in = hosts_conf, 0
        self.run, self.now, self.off = run, now, off
        self.degraded = self.sights = self.uplink_bad = self.scan_in = 0
        self.backup_since = 0.0

    # --- facts
    def active(self, dev):
        code, out = self.run("nmcli", "-g", "GENERAL.STATE,GENERAL.CONNECTION", "device", "show", dev)
        lines = out.splitlines()
        return lines[1] if code == 0 and len(lines) > 1 and lines[0].startswith("100") else ""

    def has_ip(self, ip):
        return f" {ip}/" in self.run("ip", "-4", "-o", "addr", "show", "dev", LAN)[1]

    def router_visible(self):
        """True/False, or None when no adapter could scan."""
        own = self.run("cat", f"/sys/class/net/{LAN}/address")[1].strip()
        for cmd in (("iw", "dev", UP, "scan"), ("iw", "dev", LAN, "scan", "ap-force")):
            code, out = self.run(*cmd, timeout=20)
            if code == 0:
                return bool(foreign_aps(out, SSID, own))
        return None

    def internet(self, dev):
        return any(self.run("ping", "-I", dev, "-c", "2", "-W", "2", ip, timeout=8)[0] == 0
                   for ip in ("1.1.1.1", "8.8.8.8"))

    # --- actions
    def learn_hosts(self):
        """Keep the fallback DHCP's reservations equal to the contact book."""
        code, out = self.run("python3", CONTACT_BOOK, "--json")
        if code != 0:
            return
        ips = book_ips(out)
        for ip in ips:
            self.run("ping", "-I", LAN, "-c", "1", "-W", "1", ip, timeout=5)
        neigh = self.run("ip", "-4", "neigh", "show", "dev", LAN)[1]
        try:
            with open(self.hosts_conf) as f:
                old = f.read()
        except FileNotFoundError:
            old = ""
        pairs = reservations(ips, neigh, old)
        new = "# Written by noobia_wifi_guard.py from the contact book; do not edit.\n"
        new += "".join(f"dhcp-host={mac},{ip}\n" for ip, mac in sorted(pairs.items()))
        if new != old:
            # dnsmasq reads every file in its folder, so stage the copy outside it.
            tmp = os.path.join(os.path.dirname(os.path.dirname(self.hosts_conf)), ".noobia-hosts.tmp")
            with open(tmp, "w") as f:
                f.write(new)
            os.replace(tmp, self.hosts_conf)
            missing = [ip for ip in ips if ip not in pairs]
            log(f"addresses kept for the fallback AP: {', '.join(sorted(pairs)) or 'none'}"
                + (f"; not seen yet: {', '.join(missing)}" if missing else ""))

    def up(self, profile, dev):
        return self.run("nmcli", "--wait", "25", "connection", "up", profile, "ifname", dev)[0] == 0

    def same_subnet(self):
        """Is the uplink on 192.168.100.x too, with its own 192.168.100.1?"""
        return " 192.168.100." in self.run("ip", "-4", "-o", "addr", "show", "dev", UP)[1]

    def be_gateway(self, shared):
        """Normally Nexus is 192.168.100.1. When the uplink uses our subnet the
        real .1 is on that side, so Nexus only answers ARP for it."""
        if shared:
            if self.has_ip(GATEWAY):
                self.run("ip", "addr", "del", f"{GATEWAY}/32", "dev", LAN)
        elif not self.has_ip(GATEWAY):
            self.run("ip", "addr", "add", f"{GATEWAY}/32", "dev", LAN)
        self.run("sysctl", "-qw", f"net.ipv4.conf.{LAN}.proxy_arp={int(shared)}",
                 f"net.ipv4.conf.{LAN}.forwarding=1", f"net.ipv4.conf.{UP}.forwarding=1")
        self.run("ip", "route", "replace" if shared else "del", f"{GATEWAY}/32", "dev", UP, "metric", "5")
        # With a shared subnet, the Noobs on our AP must win over the uplink.
        self.run("ip", "route", "replace", "192.168.100.0/24", "dev", LAN,
                 "src", LAN_IP, "metric", "5")
        self.dns_for_gateway(True)

    def dns_for_gateway(self, on):
        """Noobs that use 192.168.100.1 for DNS get an answer from our dnsmasq."""
        for proto in ("udp", "tcp"):
            rule = ("PREROUTING", "-i", LAN, "-d", GATEWAY, "-p", proto, "--dport", "53",
                    "-j", "DNAT", "--to-destination", LAN_IP)
            present = self.run("iptables", "-w", "-t", "nat", "-C", *rule)[0] == 0
            if present != on:
                self.run("iptables", "-w", "-t", "nat", "-A" if on else "-D", *rule)

    def use_uplink(self, profile):
        self.be_gateway(True)   # free 192.168.100.1 in case the uplink needs it
        ok = self.up(profile, UP)
        self.be_gateway(self.same_subnet())
        self.uplink_bad = 0
        if profile == BACKUP:
            self.backup_since = self.now()
        log(f"uplink {profile}: {'connected' if ok else 'could not connect'}")
        return ok

    def enter_ap(self):
        if not self.up(AP, LAN):
            log("could not start the Noobia AP; still trying the router")
            return
        self.degraded = self.sights = self.uplink_bad = 0
        log("Noobia router is gone: Nexus is now the Noobia AP")
        if self.active(UP) == MTEL:
            self.be_gateway(self.same_subnet())
        else:
            self.use_uplink(MTEL)

    def leave_ap(self):
        log("Noobia router is back: handing over")
        self.sights = 0
        ok = self.up(CLIENT, LAN)
        self.tidy()
        log("Nexus is a Noobia client again" if ok else "could not join the router yet; retrying")

    def tidy(self):
        """Undo what only the AP needs."""
        if self.has_ip(GATEWAY):
            self.run("ip", "addr", "del", f"{GATEWAY}/32", "dev", LAN)
        self.run("sysctl", "-qw", f"net.ipv4.conf.{LAN}.proxy_arp=0",
                 f"net.ipv4.conf.{LAN}.forwarding=0", f"net.ipv4.conf.{UP}.forwarding=0")
        self.run("ip", "route", "del", "192.168.100.0/24", "dev", LAN, "metric", "5")
        self.run("ip", "route", "del", f"{GATEWAY}/32", "dev", UP, "metric", "5")
        self.dns_for_gateway(False)
        if self.active(UP) != STANDBY:
            # Noobia is the path to the other source again.
            self.up(STANDBY, UP)

    # --- one cycle
    def step(self):
        current = self.active(LAN)
        if current == AP:
            self.step_ap()
        elif current == CLIENT and self.has_ip(LAN_IP):
            if self.degraded:
                log(f"recovered: on {CLIENT} after {self.degraded} degraded cycle(s)")
            self.degraded = 0
            if self.active(UP) in {MTEL, BACKUP} - {STANDBY} or self.has_ip(GATEWAY):
                self.tidy()
            self.learn_in -= 1
            if self.learn_in < 0:
                self.learn_in = HEARTBEAT
                self.learn_hosts()
        else:
            self.step_degraded()
        self.maintain()

    def step_degraded(self):
        self.degraded += 1
        ok = self.up(CLIENT, LAN)
        if self.degraded == 1 or self.degraded % HEARTBEAT == 0:
            log(f"degraded (cycle {self.degraded}): {LAN} not on {CLIENT}; "
                f"reconnect {'succeeded' if ok else 'failed'}")
        # Only replace a router that is really silent: two Noobia APs would
        # split the Noobs between them.
        if not ok and self.degraded >= FALL_CYCLES and not self.off():
            if self.router_visible() is False:
                self.enter_ap()

    def step_ap(self):
        self.scan_in -= 1
        if self.scan_in < 0:
            self.sights = self.sights + 1 if self.router_visible() else 0
            # Once seen, confirm on the next cycle instead of waiting a minute.
            self.scan_in = 0 if self.sights else SCAN_EVERY - 1
        if self.sights >= RETURN_SIGHTS or self.off():
            self.leave_ap()
            return
        uplink = self.active(UP)
        self.be_gateway(self.same_subnet())
        if uplink == BACKUP and self.now() - self.backup_since >= MTEL_RETRY:
            if not (self.use_uplink(MTEL) and self.internet(UP)):
                self.use_uplink(BACKUP)
            return
        self.uplink_bad = 0 if uplink and self.internet(UP) else self.uplink_bad + 1
        if self.uplink_bad >= UPLINK_BAD:
            self.use_uplink(MTEL if uplink == BACKUP else BACKUP)

    def maintain(self):
        # Both adapters can be on 192.168.100.x: the uplink answers only for itself.
        self.run("sysctl", "-qw", f"net.ipv4.conf.{UP}.arp_ignore=1", f"net.ipv4.conf.{UP}.arp_announce=2")
        if "power save: off" not in self.run("iw", "dev", LAN, "get", "power_save")[1].lower():
            self.run("iw", "dev", LAN, "set", "power_save", "off")
        if "fq_codel" not in self.run("tc", "qdisc", "show", "dev", LAN)[1]:
            self.run("tc", "qdisc", "replace", "dev", LAN, "root", "fq_codel")


def main():
    guard = Guard()
    log("started")
    while True:
        try:
            guard.step()
        except Exception as exc:  # a guard must outlive one bad cycle
            log(f"cycle failed: {type(exc).__name__}: {exc}")
        time.sleep(INTERVAL)


if __name__ == "__main__":
    main()
