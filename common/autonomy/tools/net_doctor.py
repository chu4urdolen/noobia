#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Read-only network & link diagnostics for your phone: inspect Wi-Fi link quality (bitrate, MCS, retries, noise, Nexus latency), DNS/TLS/clock health, Nexus service speed, and local LAN neighbors (ARP + passive mDNS). Actions: wifi_link (iw link/station/survey + mtr to Nexus), dns_tls (default route, DNS timing, TLS cert & RTC clock check), lan_speed (Nexus endpoint timing + optional 3s iperf3), neighbors (ip neigh + passive mDNS), full (wifi_link + dns_tls + neighbors).","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["wifi_link","dns_tls","lan_speed","neighbors","full"]},"iface":{"type":"string","description":"Wi-Fi interface name (default wlan0)."},"target":{"type":"string","description":"Target IP or host for latency/speed checks (default 192.168.100.106)."},"dns_name":{"type":"string","description":"Hostname to test DNS resolution (default example.com)."}},"required":["action"],"additionalProperties":false},"timeout":25}
"""Drop-in read-only network diagnostics tool for Lynx / Noobia Alpine hosts.

Pure Python 3.11 stdlib wrapping already-installed diagnostic binaries
(iw, mtr, ip, dig, iperf3, hwclock) with graceful degradation when a binary
is absent. Never modifies interfaces, routes, or firewall rules.
"""

from __future__ import annotations

import json
import os
import re
import select
import socket
import ssl
import subprocess
import sys
import time
import urllib.request

DEFAULT_IFACE = os.environ.get("NOOBIA_NET_IFACE", "wlan0")
DEFAULT_TARGET = os.environ.get("NOOBIA_NEXUS_IP", "192.168.100.106")
DEFAULT_DNS_NAME = "example.com"
SAFE_HOST_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
SAFE_IFACE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")


def _run(cmd: list[str], timeout: float = 6.0) -> tuple[int, str, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return 127, "", f"missing:{cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout:{cmd[0]}"
    except Exception as exc:
        return 1, "", str(exc)


def _valid_iface(name: str) -> str:
    val = (name or DEFAULT_IFACE).strip()
    if not SAFE_IFACE_RE.match(val):
        raise ValueError(f"invalid interface name: {val!r}")
    return val


def _valid_host(host: str, default: str) -> str:
    val = (host or default).strip()
    if not SAFE_HOST_RE.match(val):
        raise ValueError(f"invalid host: {val!r}")
    return val


def parse_iw_link(text: str) -> dict:
    out: dict = {"connected": False}
    if "Not connected" in text or not text.strip():
        return out
    out["connected"] = True
    for key, pat in (
        ("ssid", r"SSID:\s*(.+)"),
        ("freq_mhz", r"freq:\s*(\d+)"),
        ("signal_dbm", r"signal:\s*(-?\d+)\s*dBm"),
        ("rx_bitrate", r"rx bitrate:\s*(.+)"),
        ("tx_bitrate", r"tx bitrate:\s*(.+)"),
    ):
        m = re.search(pat, text)
        if m:
            val = m.group(1).strip()
            out[key] = int(val) if key in ("freq_mhz", "signal_dbm") else val
    return out


def parse_iw_station(text: str) -> dict:
    out: dict = {}
    for key, pat in (
        ("tx_packets", r"tx packets:\s*(\d+)"),
        ("tx_retries", r"tx retries:\s*(\d+)"),
        ("tx_failed", r"tx failed:\s*(\d+)"),
        ("rx_packets", r"rx packets:\s*(\d+)"),
        ("signal_avg_dbm", r"signal avg:\s*(-?\d+)\s*dBm"),
        ("beacon_loss", r"beacon loss:\s*(\d+)"),
        ("inactive_ms", r"inactive time:\s*(\d+)\s*ms"),
    ):
        m = re.search(pat, text)
        if m:
            out[key] = int(m.group(1))
    if out.get("tx_packets", 0) > 0 and "tx_retries" in out:
        out["tx_retry_pct"] = round(100.0 * out["tx_retries"] / out["tx_packets"], 2)
    return out


def parse_iw_survey_in_use(text: str) -> dict:
    blocks = re.split(r"Survey data from ", text)
    for blk in blocks[1:]:
        if "[in use]" not in blk:
            continue
        out: dict = {}
        for key, pat in (
            ("freq_mhz", r"frequency:\s*(\d+)\s*MHz"),
            ("noise_dbm", r"noise:\s*(-?\d+)\s*dBm"),
            ("active_ms", r"channel active time:\s*(\d+)\s*ms"),
            ("busy_ms", r"channel busy time:\s*(\d+)\s*ms"),
        ):
            m = re.search(pat, blk)
            if m:
                out[key] = int(m.group(1))
        if out.get("active_ms", 0) > 0 and "busy_ms" in out:
            out["channel_busy_pct"] = round(100.0 * out["busy_ms"] / out["active_ms"], 1)
        return out
    return {}


def parse_mtr_report(text: str) -> list[dict]:
    hops = []
    for line in text.splitlines():
        m = re.match(
            r"^\s*\d+\.\|\-\-\s+(\S+)\s+([\d.]+)%\s+(\d+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)",
            line,
        )
        if m:
            hops.append({
                "host": m.group(1),
                "loss_pct": float(m.group(2)),
                "sent": int(m.group(3)),
                "avg_ms": float(m.group(5)),
                "best_ms": float(m.group(6)),
                "worst_ms": float(m.group(7)),
                "stdev_ms": float(m.group(8)),
            })
    return hops


def action_wifi_link(iface: str, target: str) -> dict:
    rc_l, out_l, err_l = _run(["iw", "dev", iface, "link"], timeout=4.0)
    rc_s, out_s, _ = _run(["iw", "dev", iface, "station", "dump"], timeout=4.0)
    rc_v, out_v, _ = _run(["iw", "dev", iface, "survey", "dump"], timeout=4.0)
    rc_m, out_m, err_m = _run(["mtr", "-n", "-c", "4", "-r", target], timeout=10.0)
    result = {
        "ok": True,
        "action": "wifi_link",
        "iface": iface,
        "target": target,
        "link": parse_iw_link(out_l) if rc_l == 0 else {"error": err_l.strip()},
        "station": parse_iw_station(out_s) if rc_s == 0 else {},
        "survey": parse_iw_survey_in_use(out_v) if rc_v == 0 else {},
        "mtr": parse_mtr_report(out_m) if rc_m == 0 else {"error": err_m.strip()},
    }
    return result


def action_dns_tls(dns_name: str, target: str) -> dict:
    rc_r, out_r, err_r = _run(["ip", "route", "get", "1.1.1.1"], timeout=3.0)
    route = out_r.splitlines()[0].strip() if rc_r == 0 and out_r.strip() else f"error:{err_r.strip()}"

    t0 = time.monotonic()
    dns_info: dict = {"name": dns_name}
    try:
        infos = socket.getaddrinfo(dns_name, 443, type=socket.SOCK_STREAM)
        addrs = sorted({i[4][0] for i in infos})[:6]
        dns_info.update({"ok": True, "ms": round((time.monotonic() - t0) * 1000, 1), "addrs": addrs})
    except Exception as exc:
        dns_info.update({"ok": False, "ms": round((time.monotonic() - t0) * 1000, 1), "error": str(exc)})

    tls_info: dict = {"host": target, "port": 112}
    t1 = time.monotonic()
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        with socket.create_connection((target, 112), timeout=3.0) as sock:
            with ctx.wrap_socket(sock, server_hostname=target) as ssock:
                tls_info.update({
                    "ok": True,
                    "ms": round((time.monotonic() - t1) * 1000, 1),
                    "version": ssock.version(),
                })
    except Exception as exc:
        tls_info.update({"ok": False, "ms": round((time.monotonic() - t1) * 1000, 1), "error": str(exc)})

    rtc_info: dict = {"sys_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if os.path.exists("/dev/rtc0"):
        rc_hw, out_hw, err_hw = _run(["hwclock", "-r", "-u", "-f", "/dev/rtc0"], timeout=3.0)
        rtc_info["rtc0"] = out_hw.strip() if rc_hw == 0 else f"error:{err_hw.strip()}"
    else:
        rtc_info["rtc0"] = "absent"

    return {
        "ok": True,
        "action": "dns_tls",
        "default_route": route,
        "dns": dns_info,
        "nexus_tls": tls_info,
        "clock": rtc_info,
    }


def action_lan_speed(target: str) -> dict:
    endpoints = [
        ("inference_health", f"http://{target}:8080/health"),
        ("inference_gpu", f"http://{target}:8080/gpu/status"),
    ]
    probes = {}
    for label, url in endpoints:
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(url, timeout=3.0) as resp:
                body = resp.read(256)
                probes[label] = {
                    "ok": resp.status == 200,
                    "status": resp.status,
                    "ms": round((time.monotonic() - t0) * 1000, 1),
                    "bytes": len(body),
                }
        except Exception as exc:
            probes[label] = {"ok": False, "ms": round((time.monotonic() - t0) * 1000, 1), "error": str(exc)}

    iperf_res: dict = {"ran": False}
    rc_i, out_i, err_i = _run(["iperf3", "-c", target, "-t", "3", "-J"], timeout=8.0)
    if rc_i == 0 and out_i.strip():
        try:
            data = json.loads(out_i)
            end = data.get("end", {})
            sent = end.get("sum_sent", {})
            recv = end.get("sum_received", {})
            iperf_res = {
                "ran": True,
                "tx_mbps": round(sent.get("bits_per_second", 0.0) / 1e6, 2),
                "rx_mbps": round(recv.get("bits_per_second", 0.0) / 1e6, 2),
                "retransmits": sent.get("retransmits", 0),
            }
        except Exception as exc:
            iperf_res = {"ran": False, "error": f"parse:{exc}"}
    else:
        iperf_res = {"ran": False, "note": "iperf3 server not reachable on target" if rc_i == 1 else err_i.strip()}

    return {"ok": True, "action": "lan_speed", "target": target, "http_probes": probes, "iperf3": iperf_res}


def parse_ip_neigh(text: str) -> list[dict]:
    items = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        state = parts[-1]
        if state not in ("REACHABLE", "STALE", "DELAY", "PROBE", "PERMANENT"):
            continue
        ip_addr = parts[0]
        dev = parts[parts.index("dev") + 1] if "dev" in parts and parts.index("dev") + 1 < len(parts) else ""
        mac = parts[parts.index("lladdr") + 1] if "lladdr" in parts and parts.index("lladdr") + 1 < len(parts) else ""
        items.append({"ip": ip_addr, "dev": dev, "mac": mac, "state": state})
    return items[:25]


def _passive_mdns_listen(duration_s: float = 1.2) -> list[str]:
    seen: set[str] = set()
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except OSError:
            pass
        sock.bind(("", 5353))
        mreq = socket.inet_aton("224.0.0.251") + socket.inet_aton("0.0.0.0")
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        sock.setblocking(False)
        end = time.monotonic() + duration_s
        while time.monotonic() < end:
            r, _, _ = select.select([sock], [], [], max(0.05, end - time.monotonic()))
            if not r:
                break
            data, addr = sock.recvfrom(2048)
            if data:
                seen.add(addr[0])
        sock.close()
    except Exception:
        pass
    return sorted(seen)[:20]


def action_neighbors() -> dict:
    rc_n, out_n, err_n = _run(["ip", "neigh", "show"], timeout=3.0)
    neigh = parse_ip_neigh(out_n) if rc_n == 0 else []
    mdns_peers = _passive_mdns_listen(1.0)
    return {
        "ok": True,
        "action": "neighbors",
        "arp_neighbors": neigh,
        "mdns_senders_1s": mdns_peers,
        "error": err_n.strip() if rc_n != 0 else "",
    }


def dispatch(req: dict) -> dict:
    action = str(req.get("action") or "").strip()
    iface = _valid_iface(str(req.get("iface") or DEFAULT_IFACE))
    target = _valid_host(str(req.get("target") or DEFAULT_TARGET), DEFAULT_TARGET)
    dns_name = _valid_host(str(req.get("dns_name") or DEFAULT_DNS_NAME), DEFAULT_DNS_NAME)
    if action == "wifi_link":
        return action_wifi_link(iface, target)
    if action == "dns_tls":
        return action_dns_tls(dns_name, target)
    if action == "lan_speed":
        return action_lan_speed(target)
    if action == "neighbors":
        return action_neighbors()
    if action == "full":
        return {
            "ok": True,
            "action": "full",
            "wifi_link": action_wifi_link(iface, target),
            "dns_tls": action_dns_tls(dns_name, target),
            "neighbors": action_neighbors(),
        }
    return {"ok": False, "error": f"unknown action {action!r}"}


def main() -> int:
    try:
        raw = sys.stdin.read().strip()
        req = json.loads(raw) if raw else {}
        if not isinstance(req, dict):
            raise ValueError("input must be a JSON object")
        out = dispatch(req)
    except Exception as exc:
        out = {"ok": False, "error": str(exc)}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
