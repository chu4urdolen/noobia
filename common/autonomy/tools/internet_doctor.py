#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Read-only Internet & LAN fleet diagnostics: check your public IP, look up any remote IP or domain via RDAP (owner/org/country), compare DNS resolvers (local vs 1.1.1.1/8.8.8.8/9.9.9.9), trace route + path MTU (mtr + ping), inspect HTTPS/TLS certs & timing, check SNTP clock offset + Wi-Fi captive portal, or check the whole Noobia LAN fleet (Nexus/Argus/Rose/router). Actions: public_ip, rdap, dns_compare, path_trace, tls_inspect, ntp_and_portal, fleet_health.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["public_ip","rdap","dns_compare","path_trace","tls_inspect","ntp_and_portal","fleet_health"]},"target":{"type":"string","description":"IP address or hostname for rdap, dns_compare, path_trace, or tls_inspect (e.g. 1.1.1.1, api.openai.com, github.com)."},"port":{"type":"integer","description":"TCP port for tls_inspect (default 443)."},"record":{"type":"string","enum":["A","AAAA","MX","TXT","CNAME","NS"],"description":"DNS record type for dns_compare (default A)."}},"required":["action"],"additionalProperties":false},"timeout":25}
"""Drop-in read-only Internet & Noobia LAN fleet diagnostics for Lynx.

Pure Python 3.11 stdlib + dig/mtr/ping already on Lynx. Strictly read-only:
no port scanning, no spoofing, no active exploitation, bounded timeouts.
"""

from __future__ import annotations

import datetime
import ipaddress
import json
import os
import re
import socket
import ssl
import struct
import subprocess
import sys
import time
import urllib.request

SAFE_TARGET_RE = re.compile(r"^[A-Za-z0-9.:_-]{1,128}$")
NTP_DELTA = 2208988800  # 1900 -> 1970 epoch offset

DEFAULT_FLEET = (
    ("router", "192.168.100.1", 80),
    ("nexus_inference", "192.168.100.106", 8080),
    ("nexus_web", "192.168.100.106", 112),
    ("argus_pi", "192.168.100.105", 22),
)


def _run(cmd: list[str], timeout: float = 8.0) -> tuple[int, str, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return 127, "", f"missing:{cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout:{cmd[0]}"
    except Exception as exc:
        return 1, "", str(exc)


def _valid_target(val: str, default: str = "") -> str:
    s = (val or default).strip()
    if not s or not SAFE_TARGET_RE.match(s) or s.startswith("-"):
        raise ValueError(f"invalid target: {s!r}")
    return s


def _http_json(url: str, timeout: float = 5.0) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "Noobia-Lynx-Diag/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read(65536).decode("utf-8", errors="replace"))


def _http_text(url: str, timeout: float = 5.0) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "Noobia-Lynx-Diag/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read(4096).decode("utf-8", errors="replace").strip()


def action_public_ip() -> dict:
    out: dict = {"ok": True, "action": "public_ip"}
    for label, url in (("ipv4", "https://api.ipify.org"), ("ipv6", "https://api6.ipify.org")):
        try:
            st, txt = _http_text(url, timeout=4.0)
            out[label] = txt if st == 200 else f"http_{st}"
        except Exception as exc:
            out[label] = f"unavailable:{type(exc).__name__}"
    return out


def parse_rdap_summary(data: dict) -> dict:
    out: dict = {
        "handle": data.get("handle", ""),
        "name": data.get("name", ""),
        "country": data.get("country", ""),
        "start_address": data.get("startAddress", ""),
        "end_address": data.get("endAddress", ""),
        "ip_version": data.get("ipVersion", ""),
        "ldh_name": data.get("ldhName", ""),
        "status": (data.get("status") or [])[:5],
    }
    orgs = []
    for ent in data.get("entities") or []:
        roles = ent.get("roles") or []
        vcard = ent.get("vcardArray") or []
        fn = ""
        if len(vcard) == 2 and isinstance(vcard[1], list):
            for row in vcard[1]:
                if isinstance(row, list) and len(row) >= 4 and row[0] == "fn":
                    fn = str(row[3])
                    break
        if fn or roles:
            orgs.append({"name": fn, "roles": roles[:3]})
    if orgs:
        out["entities"] = orgs[:4]
    return {k: v for k, v in out.items() if v}


def action_rdap(target: str) -> dict:
    tgt = _valid_target(target, "1.1.1.1")
    is_ip = False
    try:
        ipaddress.ip_address(tgt)
        is_ip = True
    except ValueError:
        is_ip = False
    url = f"https://rdap.org/ip/{tgt}" if is_ip else f"https://rdap.org/domain/{tgt}"
    try:
        data = _http_json(url, timeout=6.0)
        return {"ok": True, "action": "rdap", "target": tgt, "kind": "ip" if is_ip else "domain",
                "summary": parse_rdap_summary(data)}
    except Exception as exc:
        return {"ok": False, "action": "rdap", "target": tgt, "error": str(exc)}


def parse_dig_short(text: str) -> list[str]:
    return [l.strip() for l in text.splitlines() if l.strip() and not l.startswith(";")][:8]


def action_dns_compare(target: str, record: str = "A") -> dict:
    tgt = _valid_target(target, "example.com")
    rec = record if record in ("A", "AAAA", "MX", "TXT", "CNAME", "NS") else "A"
    resolvers = [("local", None), ("cloudflare", "1.1.1.1"), ("google", "8.8.8.8"), ("quad9", "9.9.9.9")]
    results = {}
    for label, srv in resolvers:
        cmd = ["dig", "+time=2", "+tries=1", "+short"]
        if srv:
            cmd.append(f"@{srv}")
        cmd += [tgt, rec]
        t0 = time.monotonic()
        rc, out, err = _run(cmd, timeout=4.0)
        ms = round((time.monotonic() - t0) * 1000, 1)
        results[label] = {
            "ok": rc == 0,
            "ms": ms,
            "answers": parse_dig_short(out) if rc == 0 else [],
            "error": err.strip() if rc != 0 else "",
        }
    return {"ok": True, "action": "dns_compare", "target": tgt, "record": rec, "resolvers": results}


def parse_mtr_hops(text: str) -> list[dict]:
    hops = []
    for line in text.splitlines():
        m = re.match(
            r"^\s*(\d+)\.\|\-\-\s+(\S+)\s+([\d.]+)%\s+(\d+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)",
            line,
        )
        if m:
            hops.append({
                "hop": int(m.group(1)),
                "host": m.group(2),
                "loss_pct": float(m.group(3)),
                "avg_ms": float(m.group(6)),
                "stdev_ms": float(m.group(9)),
            })
    return hops[:15]


def action_path_trace(target: str) -> dict:
    tgt = _valid_target(target, "1.1.1.1")
    rc_m, out_m, err_m = _run(["mtr", "-n", "-c", "3", "-r", tgt], timeout=12.0)
    # Check 1500-byte path MTU (1472 payload + 28 IP/ICMP header)
    rc_p, _, err_p = _run(["ping", "-c", "1", "-W", "2", "-M", "do", "-s", "1472", tgt], timeout=4.0)
    return {
        "ok": True,
        "action": "path_trace",
        "target": tgt,
        "hops": parse_mtr_hops(out_m) if rc_m == 0 else {"error": err_m.strip()},
        "mtu_1500_ok": rc_p == 0,
        "mtu_note": "ok" if rc_p == 0 else (err_p.strip() or "df_probe_failed"),
    }


def action_tls_inspect(target: str, port: int = 443) -> dict:
    tgt = _valid_target(target, "api.openai.com")
    p = int(port) if 1 <= int(port) <= 65535 else 443
    t0 = time.monotonic()
    try:
        ip = socket.getaddrinfo(tgt, p, type=socket.SOCK_STREAM)[0][4][0]
        t_dns = round((time.monotonic() - t0) * 1000, 1)
        t1 = time.monotonic()
        ctx = ssl.create_default_context()
        with socket.create_connection((tgt, p), timeout=5.0) as sock:
            t_tcp = round((time.monotonic() - t1) * 1000, 1)
            t2 = time.monotonic()
            with ctx.wrap_socket(sock, server_hostname=tgt) as ssock:
                t_tls = round((time.monotonic() - t2) * 1000, 1)
                cert = ssock.getpeercert() or {}
                not_after = cert.get("notAfter", "")
                days_left = None
                if not_after:
                    try:
                        exp = datetime.datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z").replace(
                            tzinfo=datetime.timezone.utc
                        )
                        days_left = round((exp - datetime.datetime.now(datetime.timezone.utc)).total_seconds() / 86400, 1)
                    except ValueError:
                        pass
                issuer = dict(x[0] for x in (cert.get("issuer") or ()) if x)
                sans = [v for k, v in (cert.get("subjectAltName") or ()) if k == "DNS"][:6]
                return {
                    "ok": True,
                    "action": "tls_inspect",
                    "target": tgt,
                    "port": p,
                    "ip": ip,
                    "tls_version": ssock.version(),
                    "cipher": (ssock.cipher() or ("",))[0],
                    "issuer_cn": issuer.get("commonName", ""),
                    "not_after": not_after,
                    "days_left": days_left,
                    "sans": sans,
                    "timing_ms": {"dns": t_dns, "tcp": t_tcp, "tls": t_tls},
                }
    except Exception as exc:
        return {"ok": False, "action": "tls_inspect", "target": tgt, "port": p, "error": str(exc)}


def sntp_offset_ms(server: str = "pool.ntp.org", timeout: float = 3.0) -> dict:
    pkt = b"\x1b" + 47 * b"\0"
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(timeout)
        t1 = time.time()
        sock.sendto(pkt, (server, 123))
        data, _ = sock.recvfrom(1024)
        t4 = time.time()
        sock.close()
        if len(data) < 48:
            return {"ok": False, "error": "short_reply"}
        tx_sec, tx_frac = struct.unpack("!II", data[40:48])
        server_ts = (tx_sec - NTP_DELTA) + (tx_frac / 2**32)
        offset_ms = round((server_ts - (t1 + t4) / 2.0) * 1000.0, 1)
        rtt_ms = round((t4 - t1) * 1000.0, 1)
        return {"ok": True, "server": server, "offset_ms": offset_ms, "rtt_ms": rtt_ms}
    except Exception as exc:
        return {"ok": False, "server": server, "error": str(exc)}


def action_ntp_and_portal() -> dict:
    ntp = sntp_offset_ms("pool.ntp.org", timeout=3.0)
    portal: dict = {"url": "http://connectivitycheck.gstatic.com/generate_204"}
    t0 = time.monotonic()
    try:
        req = urllib.request.Request(portal["url"], headers={"User-Agent": "Noobia-Lynx-Diag/1.0"})
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            portal.update({
                "ok": resp.status == 204,
                "status": resp.status,
                "captive_portal_detected": resp.status != 204,
                "ms": round((time.monotonic() - t0) * 1000, 1),
            })
    except Exception as exc:
        portal.update({"ok": False, "error": str(exc)})
    return {"ok": True, "action": "ntp_and_portal", "ntp": ntp, "captive_portal": portal}


def action_fleet_health() -> dict:
    peers = {}
    for name, host, port in DEFAULT_FLEET:
        t0 = time.monotonic()
        try:
            with socket.create_connection((host, port), timeout=2.0):
                peers[name] = {"host": host, "port": port, "reachable": True,
                               "ms": round((time.monotonic() - t0) * 1000, 1)}
        except Exception as exc:
            peers[name] = {"host": host, "port": port, "reachable": False,
                           "ms": round((time.monotonic() - t0) * 1000, 1), "error": type(exc).__name__}
    return {"ok": True, "action": "fleet_health", "peers": peers}


def dispatch(req: dict) -> dict:
    action = str(req.get("action") or "").strip()
    target = str(req.get("target") or "").strip()
    port = int(req.get("port") or 443)
    record = str(req.get("record") or "A").strip().upper()
    if action == "public_ip":
        return action_public_ip()
    if action == "rdap":
        return action_rdap(target or "1.1.1.1")
    if action == "dns_compare":
        return action_dns_compare(target or "example.com", record)
    if action == "path_trace":
        return action_path_trace(target or "1.1.1.1")
    if action == "tls_inspect":
        return action_tls_inspect(target or "api.openai.com", port)
    if action == "ntp_and_portal":
        return action_ntp_and_portal()
    if action == "fleet_health":
        return action_fleet_health()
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
