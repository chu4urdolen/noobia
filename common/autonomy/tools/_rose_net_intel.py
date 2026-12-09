#!/usr/bin/env python3
"""Read-only network security baseline, traffic rates, SSDP/mDNS discovery, and history.

Implements the 4 remaining defensive/observational ideas from /noobia/lynx/FROM_ROSE:
- net_security: baseline-compared gateway IP/MAC, DNS servers, and serving AP BSSID.
- traffic: per-interface RX/TX rates, drops, errors (/proc/net/dev) + TCP retrans/fails (/proc/net/snmp).
- service_discovery: LAN SSDP (UDP 1900) + passive mDNS (UDP 5353) service discovery.
- net_history: bounded JSONL memory of familiar networks + anomaly diff vs prior visits.

Pure Python 3.11 stdlib. Strictly read-only on network interfaces and routes.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import select
import socket
import subprocess
import time

DEFAULT_STATE_DIR = os.environ.get("NOOBIA_DIAG_STATE_DIR", "/var/lib/noobia/diag")
MAX_HISTORY = 200


def _run(cmd: list[str], timeout: float = 4.0) -> tuple[int, str, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return r.returncode, r.stdout, r.stderr
    except Exception as exc:
        return 1, "", str(exc)


def parse_proc_net_dev(text: str) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for line in text.splitlines()[2:]:
        if ":" not in line:
            continue
        iface, rest = line.split(":", 1)
        iface = iface.strip()
        cols = rest.split()
        if len(cols) < 16 or iface == "lo":
            continue
        out[iface] = {
            "rx_bytes": int(cols[0]), "rx_packets": int(cols[1]),
            "rx_errs": int(cols[2]), "rx_drop": int(cols[3]),
            "tx_bytes": int(cols[8]), "tx_packets": int(cols[9]),
            "tx_errs": int(cols[10]), "tx_drop": int(cols[11]),
        }
    return out


def parse_proc_net_snmp_tcp(text: str) -> dict[str, int]:
    lines = [l for l in text.splitlines() if l.startswith("Tcp:")]
    if len(lines) < 2:
        return {}
    keys = lines[0].split()[1:]
    vals = lines[1].split()[1:]
    raw = {k: int(v) for k, v in zip(keys, vals) if v.lstrip("-").isdigit()}
    want = ("ActiveOpens", "PassiveOpens", "AttemptFails", "EstabResets", "CurrEstab",
            "InSegs", "OutSegs", "RetransSegs", "InErrs", "OutRsts")
    return {k: raw[k] for k in want if k in raw}


def action_traffic(sample_s: float = 1.0, dev_path: str = "/proc/net/dev",
                   snmp_path: str = "/proc/net/snmp") -> dict:
    try:
        s1 = parse_proc_net_dev(Path(dev_path).read_text(encoding="utf-8", errors="replace"))
        t1 = time.monotonic()
        time.sleep(max(0.1, min(2.0, float(sample_s))))
        s2 = parse_proc_net_dev(Path(dev_path).read_text(encoding="utf-8", errors="replace"))
        dt = max(0.05, time.monotonic() - t1)
    except OSError as exc:
        return {"ok": False, "action": "traffic", "error": str(exc)}

    ifaces = {}
    for name, c2 in s2.items():
        c1 = s1.get(name, c2)
        if c2["rx_bytes"] == 0 and c2["tx_bytes"] == 0:
            continue
        ifaces[name] = {
            "rx_kbps": round((c2["rx_bytes"] - c1["rx_bytes"]) / dt / 1024.0, 2),
            "tx_kbps": round((c2["tx_bytes"] - c1["tx_bytes"]) / dt / 1024.0, 2),
            "rx_drop": c2["rx_drop"],
            "tx_drop": c2["tx_drop"],
            "rx_errs": c2["rx_errs"],
            "tx_errs": c2["tx_errs"],
        }

    tcp = {}
    try:
        tcp = parse_proc_net_snmp_tcp(Path(snmp_path).read_text(encoding="utf-8", errors="replace"))
        if tcp.get("OutSegs", 0) > 0 and "RetransSegs" in tcp:
            tcp["retrans_pct"] = round(100.0 * tcp["RetransSegs"] / tcp["OutSegs"], 3)
    except OSError:
        pass

    return {"ok": True, "action": "traffic", "sample_s": round(dt, 2), "interfaces": ifaces, "tcp": tcp}


def parse_resolv_conf(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("nameserver "):
            parts = line.split()
            if len(parts) >= 2:
                out.append(parts[1])
    return out


def _current_net_fingerprint(iface: str = "wlan0") -> dict:
    gw_ip, gw_dev, gw_mac = "", "", ""
    rc, out, _ = _run(["ip", "route", "show", "default"])
    if rc == 0 and out.strip():
        parts = out.splitlines()[0].split()
        if "via" in parts and parts.index("via") + 1 < len(parts):
            gw_ip = parts[parts.index("via") + 1]
        if "dev" in parts and parts.index("dev") + 1 < len(parts):
            gw_dev = parts[parts.index("dev") + 1]
    if gw_ip:
        rc_n, out_n, _ = _run(["ip", "neigh", "show", gw_ip])
        if rc_n == 0 and "lladdr" in out_n:
            parts = out_n.split()
            if "lladdr" in parts and parts.index("lladdr") + 1 < len(parts):
                gw_mac = parts[parts.index("lladdr") + 1].lower()

    dns = []
    try:
        dns = parse_resolv_conf(Path("/etc/resolv.conf").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        pass

    ssid, bssid, freq = "", "", 0
    rc_w, out_w, _ = _run(["iw", "dev", iface, "link"])
    if rc_w == 0 and "Connected to " in out_w:
        m = re.search(r"Connected to ([0-9a-fA-F:]{17})", out_w)
        if m:
            bssid = m.group(1).lower()
        m = re.search(r"SSID:\s*(.+)", out_w)
        if m:
            ssid = m.group(1).strip()
        m = re.search(r"freq:\s*(\d+)", out_w)
        if m:
            freq = int(m.group(1))

    return {
        "ssid": ssid, "bssid": bssid, "freq_mhz": freq,
        "gateway_ip": gw_ip, "gateway_dev": gw_dev, "gateway_mac": gw_mac,
        "dns_servers": dns,
    }


def compare_security_baseline(current: dict, baseline: dict | None) -> list[str]:
    if not baseline:
        return []
    alerts = []
    if baseline.get("gateway_ip") and current.get("gateway_ip") != baseline.get("gateway_ip"):
        alerts.append(f"gateway_ip_changed:{baseline.get('gateway_ip')}->{current.get('gateway_ip')}")
    if baseline.get("gateway_mac") and current.get("gateway_mac") and current["gateway_mac"] != baseline["gateway_mac"]:
        alerts.append(f"gateway_mac_changed:{baseline['gateway_mac']}->{current['gateway_mac']}")
    if baseline.get("dns_servers") and current.get("dns_servers") != baseline.get("dns_servers"):
        alerts.append(f"dns_changed:{baseline['dns_servers']}->{current.get('dns_servers')}")
    if (baseline.get("ssid") and current.get("ssid") == baseline.get("ssid")
            and baseline.get("bssid") and current.get("bssid")
            and current["bssid"] != baseline["bssid"]):
        alerts.append(f"ap_bssid_changed_for_same_ssid:{baseline['bssid']}->{current['bssid']}")
    return alerts


def action_net_security(iface: str = "wlan0", state_dir: str = DEFAULT_STATE_DIR) -> dict:
    cur = _current_net_fingerprint(iface)
    sdir = Path(state_dir)
    bfile = sdir / "net_baseline.json"
    baselines: dict = {}
    if bfile.is_file():
        try:
            baselines = json.loads(bfile.read_text(encoding="utf-8"))
        except Exception:
            baselines = {}

    key = cur["ssid"] or cur["gateway_ip"] or "unknown"
    prev = baselines.get(key)
    alerts = compare_security_baseline(cur, prev)
    baseline_created = False
    if prev is None and key != "unknown":
        baselines[key] = cur
        try:
            sdir.mkdir(parents=True, exist_ok=True)
            tmp = bfile.with_name(".net_baseline.json.tmp")
            tmp.write_text(json.dumps(baselines, indent=2) + "\n", encoding="utf-8")
            tmp.replace(bfile)
            baseline_created = True
        except OSError:
            pass

    return {
        "ok": True,
        "action": "net_security",
        "network_key": key,
        "current": cur,
        "baseline_created": baseline_created,
        "alerts": alerts,
        "status": "anomalies_detected" if alerts else "clean",
    }


def action_service_discovery(timeout_s: float = 1.5) -> dict:
    """Discover local LAN services via read-only SSDP M-SEARCH + passive mDNS."""
    ssdp_found: dict[str, dict] = {}
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.settimeout(0.3)
        msg = (
            "M-SEARCH * HTTP/1.1\r\n"
            "HOST: 239.255.255.250:1900\r\n"
            "MAN: \"ssdp:discover\"\r\n"
            "MX: 1\r\n"
            "ST: ssdp:all\r\n\r\n"
        ).encode("ascii")
        sock.sendto(msg, ("239.255.255.250", 1900))
        end = time.monotonic() + min(2.0, float(timeout_s))
        while time.monotonic() < end:
            r, _, _ = select.select([sock], [], [], max(0.05, end - time.monotonic()))
            if not r:
                break
            data, addr = sock.recvfrom(2048)
            txt = data.decode("utf-8", errors="replace")
            st = re.search(r"(?i)^ST:\s*(.+)$", txt, re.M)
            srv = re.search(r"(?i)^SERVER:\s*(.+)$", txt, re.M)
            loc = re.search(r"(?i)^LOCATION:\s*(.+)$", txt, re.M)
            ip = addr[0]
            if ip not in ssdp_found:
                ssdp_found[ip] = {
                    "ip": ip,
                    "server": srv.group(1).strip()[:60] if srv else "",
                    "st": st.group(1).strip()[:60] if st else "",
                    "location": loc.group(1).strip()[:80] if loc else "",
                }
        sock.close()
    except Exception:
        pass

    mdns_peers: set[str] = set()
    try:
        msock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        msock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            msock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except OSError:
            pass
        msock.bind(("", 5353))
        mreq = socket.inet_aton("224.0.0.251") + socket.inet_aton("0.0.0.0")
        msock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        msock.setblocking(False)
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            r, _, _ = select.select([msock], [], [], max(0.05, end - time.monotonic()))
            if not r:
                break
            data, addr = msock.recvfrom(2048)
            if data:
                mdns_peers.add(addr[0])
        msock.close()
    except Exception:
        pass

    return {
        "ok": True,
        "action": "service_discovery",
        "ssdp_devices": list(ssdp_found.values())[:15],
        "mdns_peers": sorted(mdns_peers)[:15],
    }


def action_net_history(iface: str = "wlan0", state_dir: str = DEFAULT_STATE_DIR) -> dict:
    cur = _current_net_fingerprint(iface)
    cur["ts"] = int(time.time())
    cur["utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(cur["ts"]))
    sdir = Path(state_dir)
    hfile = sdir / "net_history.jsonl"

    history: list[dict] = []
    if hfile.is_file():
        for line in hfile.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                history.append(json.loads(line))
            except Exception:
                continue

    key = cur["ssid"] or cur["gateway_ip"] or "unknown"
    prior_same = [h for h in history if (h.get("ssid") or h.get("gateway_ip")) == key]
    familiar = len(prior_same) > 0
    diffs = compare_security_baseline(cur, prior_same[-1]) if prior_same else []

    history.append(cur)
    history = history[-MAX_HISTORY:]
    try:
        sdir.mkdir(parents=True, exist_ok=True)
        tmp = hfile.with_name(".net_history.jsonl.tmp")
        tmp.write_text("\n".join(json.dumps(x, separators=(",", ":")) for x in history) + "\n", encoding="utf-8")
        tmp.replace(hfile)
    except OSError:
        pass

    known_ssids = sorted({h.get("ssid", "") for h in history if h.get("ssid")})
    return {
        "ok": True,
        "action": "net_history",
        "current_network": key,
        "familiar": familiar,
        "times_seen": len(prior_same) + 1,
        "known_networks": known_ssids[:20],
        "total_records": len(history),
        "changes_since_last": diffs,
    }
