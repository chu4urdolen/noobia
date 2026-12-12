#!/usr/bin/env python3
"""noobia-wifi-prefer: keep a Wi-Fi adapter on Noobia's preferred network.

Noobia's Wi-Fi order (Tom, 2026-12-12) lives in ``wifi-order.json`` next to
this file:

* ``prefer``: MTEL-4064, and Noobia, which is the repeater extending
  MTEL-4064 (the same LAN, so either one counts as "home");
* ``fallback``: M-Tel_1F6C, used only while no preferred network is there.

Both routers use 192.168.100.0/24 with the gateway at .1, so a Noob keeps its
own address (.105, .106, .107, ...) on either one. The two are still separate
LANs: a Noob on 1F6C cannot reach one on 4064.

The network stack (NetworkManager or wpa_supplicant) already falls back on
its own, through profile priorities. What it never does is come *back*: once
on 1F6C it stays there. This watcher does only that. When the adapter is on a
fallback network and a preferred one has been seen at a usable signal in
``confirm_scans`` scans in a row, it asks the stack to move. If the move
fails, the stack is left to reconnect by itself and the watcher waits
``backoff_s`` before trying again.

It never reboots, never restarts services, and never touches another
adapter (Principle 10). Each command has a timeout.

Usage::

    wifi_prefer.py --device wlx20e017103ffb [--backend nm|wpa] [--once]
    wifi_prefer.py --device wlan0 --status       # one JSON line, then exit
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ORDER_FILE = os.environ.get("NOOBIA_WIFI_ORDER", os.path.join(HERE, "wifi-order.json"))


def log(text):
    print(f"[wifi-prefer] {text}", flush=True)


def run(cmd, timeout=30):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout
    except (subprocess.TimeoutExpired, OSError) as exc:
        return 124, str(exc)


def load_order(path=ORDER_FILE):
    with open(path) as f:
        cfg = json.load(f)
    cfg.setdefault("min_signal", 40)
    cfg.setdefault("confirm_scans", 3)
    cfg.setdefault("interval_s", 60)
    cfg.setdefault("backoff_s", 600)
    return cfg


def split_nmcli(line):
    """Split one `nmcli -t` line on unescaped colons."""
    out, cur, esc = [], "", False
    for ch in line:
        if esc:
            cur += ch; esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out.append(cur); cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


class NM:
    """NetworkManager backend (Nexus, Argus)."""

    def __init__(self, dev, run=run):
        self.dev, self.run = dev, run

    def current(self):
        rc, out = self.run(["nmcli", "-t", "-f", "GENERAL.STATE,GENERAL.CONNECTION",
                            "device", "show", self.dev])
        if rc:
            return None
        vals = dict(split_nmcli(l)[:2] for l in out.splitlines() if ":" in l)
        if not vals.get("GENERAL.STATE", "").startswith("100"):
            return None
        name = vals.get("GENERAL.CONNECTION", "")
        rc, ssid = self.run(["nmcli", "-g", "802-11-wireless.ssid", "connection", "show", name])
        return ssid.strip() if rc == 0 else None

    def scan(self):
        rc, out = self.run(["nmcli", "-t", "-f", "SSID,SIGNAL", "device", "wifi", "list",
                            "ifname", self.dev, "--rescan", "auto"], timeout=45)
        best = {}
        for line in out.splitlines() if rc == 0 else []:
            parts = split_nmcli(line)
            if len(parts) >= 2 and parts[0] and parts[1].isdigit():
                best[parts[0]] = max(best.get(parts[0], 0), int(parts[1]))
        return best

    def profile_for(self, ssid):
        rc, out = self.run(["nmcli", "-t", "-f", "NAME,TYPE,AUTOCONNECT-PRIORITY",
                            "connection", "show"])
        cands = []
        for line in out.splitlines() if rc == 0 else []:
            name, typ, prio = (split_nmcli(line) + ["", "", "0"])[:3]
            if typ != "802-11-wireless":
                continue
            rc2, got = self.run(["nmcli", "-g", "802-11-wireless.ssid,connection.interface-name,"
                                 "connection.autoconnect,802-11-wireless.mode", "connection", "show", name])
            fields = got.strip().split("\n")
            if rc2 or len(fields) < 4:
                continue
            p_ssid, ifname, auto, mode = fields[:4]
            if p_ssid == ssid and ifname in ("", self.dev) and auto == "yes" and mode != "ap":
                cands.append((int(prio or 0), name))
        return max(cands)[1] if cands else None

    def switch(self, ssid):
        name = self.profile_for(ssid)
        if not name:
            return False, f"no autoconnect profile for {ssid} on {self.dev}"
        rc, out = self.run(["nmcli", "--wait", "45", "connection", "up", name, "ifname", self.dev],
                           timeout=60)
        if rc == 0:
            return True, f"profile {name}"
        # Leave the adapter connected to something: let NM pick by priority.
        self.run(["nmcli", "--wait", "45", "device", "connect", self.dev], timeout=60)
        return False, f"nmcli up {name} failed: {out.strip()[-160:]}"


class WPA:
    """wpa_supplicant backend (Lynx, other Alpine/BusyBox Noobs)."""

    def __init__(self, dev, run=run, ctrl=None, client_dir=None):
        self.dev, self.run = dev, run
        # client_dir: where wpa_cli puts its reply socket. Lynx's supplicant
        # starts before her /tmp exists, so its replies only reach /run.
        self.base = (["wpa_cli"] + (["-p", ctrl] if ctrl else [])
                     + (["-s", client_dir] if client_dir else []) + ["-i", dev])

    def cli(self, *args, timeout=15):
        return self.run(self.base + list(args), timeout=timeout)

    def current(self):
        rc, out = self.cli("status")
        vals = dict(l.split("=", 1) for l in out.splitlines() if "=" in l) if rc == 0 else {}
        return vals.get("ssid") if vals.get("wpa_state") == "COMPLETED" else None

    def scan(self):
        self.cli("scan")
        time.sleep(4)
        rc, out = self.cli("scan_results")
        best = {}
        for line in out.splitlines()[1:] if rc == 0 else []:
            parts = line.split("\t")
            if len(parts) >= 5 and parts[4]:
                # dBm to a 0-100 figure like NetworkManager's: -90 -> 20, -50 -> 100
                pct = max(0, min(100, 2 * (int(parts[2]) + 100)))
                best[parts[4]] = max(best.get(parts[4], 0), pct)
        return best

    def networks(self, flags=False):
        rc, out = self.cli("list_networks")
        nets = []
        for line in out.splitlines()[1:] if rc == 0 else []:
            parts = line.split("\t")
            if len(parts) >= 2:
                f = parts[3] if len(parts) > 3 else ""
                nets.append((parts[0], parts[1], f) if flags else (parts[0], parts[1]))
        return nets

    def heal(self, fallback):
        """Re-enable fallback blocks left disabled (a switch cut off half-way)."""
        fixed = []
        for nid, ssid, f in self.networks(flags=True):
            if ssid in fallback and "DISABLED" in f:
                self.cli("enable_network", nid)
                fixed.append(ssid)
        return fixed

    def switch(self, ssid, fallback):
        """Disable the fallback blocks for a moment so the supplicant must pick
        the preferred one, then enable them again whatever happens."""
        nets = self.networks()
        if not any(s == ssid for _, s in nets):
            return False, f"no network block for {ssid}"
        held = [nid for nid, s in nets if s in fallback]
        ok = False
        try:
            for nid in held:
                self.cli("disable_network", nid)
            self.cli("reassociate")
            for _ in range(30):
                time.sleep(1)
                if self.current() == ssid:
                    ok = True
                    break
        finally:
            for nid in held:
                self.cli("enable_network", nid)
        if not ok:
            self.cli("reassociate")
            return False, f"{ssid} did not complete in 30 s"
        # Tell the LAN (the MTEL router's ARP cache) where our address lives now.
        rc, out = self.run(["ip", "-4", "-o", "addr", "show", "dev", self.dev])
        for word in out.split():
            if word.count(".") == 3 and "/" in word and shutil.which("arping"):
                self.run(["arping", "-U", "-c", "2", "-I", self.dev, word.split("/")[0]], timeout=10)
                break
        return True, "wpa reassociated"


class Watcher:
    def __init__(self, backend, cfg, now=time.monotonic):
        self.b, self.cfg, self.now = backend, cfg, now
        self.streak, self.not_before = 0, 0.0

    def tier(self, ssid):
        if ssid in self.cfg["prefer"]:
            return "prefer"
        if ssid in self.cfg["fallback"]:
            return "fallback"
        return None if ssid is None else "other"

    def step(self):
        if hasattr(self.b, "heal"):
            fixed = self.b.heal(self.cfg["fallback"])
            if fixed:
                log(f"re-enabled fallback {fixed} left disabled by an interrupted switch")
        ssid = self.b.current()
        tier = self.tier(ssid)
        if tier != "fallback":
            self.streak = 0
            return {"ssid": ssid, "tier": tier, "action": "none"}
        seen = self.b.scan()
        good = [s for s in self.cfg["prefer"] if seen.get(s, 0) >= self.cfg["min_signal"]]
        if not good:
            self.streak = 0
            return {"ssid": ssid, "tier": tier, "action": "wait", "preferred_seen": {}}
        self.streak += 1
        state = {"ssid": ssid, "tier": tier, "preferred_seen": {s: seen[s] for s in good},
                 "streak": self.streak}
        if self.streak < self.cfg["confirm_scans"] or self.now() < self.not_before:
            return {**state, "action": "wait"}
        target = good[0]
        if isinstance(self.b, WPA):
            ok, why = self.b.switch(target, self.cfg["fallback"])
        else:
            ok, why = self.b.switch(target)
        self.streak = 0
        if not ok:
            self.not_before = self.now() + self.cfg["backoff_s"]
        log(f"{'back on' if ok else 'could not return to'} {target} (was {ssid}): {why}")
        return {**state, "action": "switched" if ok else "failed", "target": target, "detail": why}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--device", required=True)
    ap.add_argument("--backend", choices=["nm", "wpa"], default=None)
    ap.add_argument("--ctrl", help="wpa_supplicant control directory (wpa backend)")
    ap.add_argument("--client-dir", help="directory for wpa_cli's reply socket (wpa backend)")
    ap.add_argument("--once", action="store_true", help="one step, print JSON, exit")
    ap.add_argument("--status", action="store_true", help="current network and tier as JSON")
    a = ap.parse_args(argv)
    backend = a.backend or ("nm" if shutil.which("nmcli") else "wpa")
    b = NM(a.device) if backend == "nm" else WPA(a.device, ctrl=a.ctrl, client_dir=a.client_dir)
    try:
        cfg = load_order()
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": f"cannot read {ORDER_FILE}: {exc}"}))
        return 1
    w = Watcher(b, cfg)
    if a.status:
        ssid = b.current()
        print(json.dumps({"device": a.device, "backend": backend, "ssid": ssid, "tier": w.tier(ssid)}))
        return 0
    if a.once:
        print(json.dumps(w.step()))
        return 0
    log(f"started on {a.device} ({backend}); prefer {cfg['prefer']}, fallback {cfg['fallback']}")
    while True:
        try:
            w.step()
        except Exception as exc:  # outlive one bad cycle
            log(f"cycle failed: {type(exc).__name__}: {exc}")
        time.sleep(cfg["interval_s"])


if __name__ == "__main__":
    sys.exit(main())
