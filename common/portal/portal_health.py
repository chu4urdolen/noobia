#!/usr/bin/env python3
"""Daily health check for Chiron (Noobia's Portal), run from Nexus over `ssh portal`.

Checks:
  1. Core services active (portal-mailbox, caddy, nftables table + enabled)
  2. Direct public HTTPS returns 404 on '/' (no redirect following) with no Noobia/Chiron/Rose/Gwyn hints
  3. Caddy TLS certificate remaining lifetime (warns below 48 h)
  4. Pending apt updates and /var/run/reboot-required (probe failure -> unknown + warn)
  5. Disk usage on /
  6. Count of SSH failed logins in the last 24 h (count only, never IPs; probe failure -> unknown + warn)

Usage:
  portal_health.py [--json] [--host portal] [--url https://...]
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import re
import ssl
import subprocess
import sys
import urllib.error
import urllib.request

CERT_WARN_HOURS = 48.0
DISK_WARN_PCT = 85
HINT_RE = re.compile(r"(?i)gwyn|rose|letter|noobia|chiron|portal")

REMOTE_PROBE = r"""
import json, shutil, subprocess
from pathlib import Path

def out(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except Exception as exc:
        return -1, "", f"{type(exc).__name__}: {exc}"

probe_errors = []
services = {}
for svc in ("portal-mailbox", "caddy"):
    rc, txt, _ = out(["systemctl", "is-active", svc])
    services[svc] = txt or f"exit:{rc}"
rc_tbl, _, _ = out(["nft", "list", "table", "inet", "noobia"])
rc_en, en_txt, _ = out(["systemctl", "is-enabled", "nftables"])
services["nftables"] = "active" if (rc_tbl == 0 and en_txt == "enabled") else f"table:{rc_tbl},enabled:{en_txt or rc_en}"

certs = {}
caddy_dir = Path("/var/lib/caddy/.local/share/caddy/certificates")
if caddy_dir.is_dir():
    for crt in sorted(caddy_dir.rglob("*.crt")):
        rc, txt, err = out(["openssl", "x509", "-in", str(crt), "-noout", "-enddate"])
        if rc == 0 and "=" in txt:
            certs[crt.stem] = txt.split("=", 1)[1].strip()
        else:
            certs[crt.stem] = ""
            probe_errors.append(f"openssl failed for {crt.stem}: {err or rc}")

rc_apt, upg, err_apt = out(["apt-get", "-s", "-o", "Debug::NoLocking=true", "upgrade"])
if rc_apt == 0:
    updates = sum(1 for line in upg.splitlines() if line.startswith("Inst "))
    sec_updates = sum(1 for line in upg.splitlines() if line.startswith("Inst ") and "security" in line.lower())
else:
    updates = None
    sec_updates = None
    probe_errors.append(f"apt-get upgrade probe failed: {err_apt or rc_apt}")

du = shutil.disk_usage("/")
disk_pct = round(100.0 * (du.total - du.free) / du.total, 1) if du.total else 0.0
disk_free_gb = round(du.free / (1024 ** 3), 2)

rc_ssh, ssh_log, err_ssh = out(["journalctl", "-u", "ssh", "--since", "24 hours ago", "--no-pager", "-q"])
if rc_ssh == 0:
    ssh_failed = sum(
        1 for line in ssh_log.splitlines()
        if any(tok in line for tok in ("Failed password", "Invalid user", "Disconnected from authenticating user", "maximum authentication attempts"))
    )
else:
    ssh_failed = None
    probe_errors.append(f"ssh journalctl probe failed: {err_ssh or rc_ssh}")

caddy_hosts = []
cf = Path("/etc/caddy/Caddyfile")
if cf.is_file():
    for line in cf.read_text(errors="replace").splitlines():
        s = line.strip()
        if s.startswith("https://") and s.endswith("{"):
            for part in s[:-1].split(","):
                u = part.strip()
                if u.startswith("https://"):
                    caddy_hosts.append(u)

print(json.dumps({
    "services": services,
    "certs_enddate": certs,
    "updates": updates,
    "security_updates": sec_updates,
    "reboot_required": Path("/var/run/reboot-required").exists(),
    "disk_used_pct": disk_pct,
    "disk_free_gb": disk_free_gb,
    "ssh_failed_24h": ssh_failed,
    "caddy_hosts": caddy_hosts,
    "probe_errors": probe_errors,
}))
"""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def parse_openssl_date(text: str) -> datetime:
    """Parse OpenSSL -enddate format, e.g. 'Dec 28 05:19:45 2026 GMT'."""
    cleaned = " ".join(text.strip().split())
    return datetime.strptime(cleaned, "%b %d %H:%M:%S %Y GMT").replace(tzinfo=timezone.utc)


def evaluate_certs(certs_enddate: dict[str, str], now: datetime | None = None) -> tuple[dict[str, dict], list[str]]:
    now = now or datetime.now(timezone.utc)
    out: dict[str, dict] = {}
    warnings: list[str] = []
    for name, raw in sorted(certs_enddate.items()):
        try:
            exp = parse_openssl_date(raw)
        except ValueError:
            out[name] = {"enddate": raw, "hours_left": None, "ok": False}
            warnings.append(f"cert {name}: unparseable enddate {raw!r}")
            continue
        hours = round((exp - now).total_seconds() / 3600.0, 1)
        ok = hours >= CERT_WARN_HOURS
        out[name] = {"enddate": exp.isoformat(), "hours_left": hours, "days_left": round(hours / 24.0, 2), "ok": ok}
        if not ok:
            warnings.append(f"cert {name}: only {hours} h left")
    if not out:
        warnings.append("no Caddy TLS certificates found")
    return out, warnings


def check_stranger_https(url: str, timeout: float = 10.0, opener=None) -> dict:
    """Verify direct public HTTPS root returns 404 without following redirects and with no Noobia hints."""
    req = urllib.request.Request(url.rstrip("/") + "/", headers={"User-Agent": "noobia-portal-health/1"})
    if opener is None:
        ctx = ssl.create_default_context()
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), _NoRedirect())
    try:
        with opener.open(req, timeout=timeout) as resp:
            code, body = resp.status, resp.read(4096).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        code, body = exc.code, exc.read(4096).decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        return {"url": url, "ok": False, "error": f"{type(exc).__name__}: {exc}"}
    leaks = bool(HINT_RE.search(body))
    return {"url": url, "code": code, "leaks_hint": leaks, "ok": (code == 404 and not leaks)}


def run_remote_probe(host: str = "portal") -> dict:
    res = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", host, "python3 -"],
        input=REMOTE_PROBE, capture_output=True, text=True, timeout=45,
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip()[-300:] or f"ssh {host} exited {res.returncode}")
    return json.loads(res.stdout)


def check_health(
    host: str = "portal",
    url: str | None = None,
    probe_fn=None,
    https_fn=None,
    now: datetime | None = None,
) -> dict:
    raw = (probe_fn or run_remote_probe)(host)
    warnings: list[str] = list(raw.get("probe_errors") or [])

    for svc, state in raw.get("services", {}).items():
        if state != "active":
            warnings.append(f"service {svc} is {state}")

    certs, cert_warns = evaluate_certs(raw.get("certs_enddate", {}), now=now)
    warnings.extend(cert_warns)

    if raw.get("disk_used_pct", 0) >= DISK_WARN_PCT:
        warnings.append(f"disk used {raw['disk_used_pct']}% ({raw.get('disk_free_gb')} GB free)")

    updates = raw.get("updates")
    sec_updates = raw.get("security_updates")
    if updates is None or sec_updates is None:
        if not any("apt-get" in w for w in warnings):
            warnings.append("apt update count unknown (probe error)")
    elif sec_updates > 0:
        warnings.append(f"{sec_updates} pending security updates")

    ssh_failed = raw.get("ssh_failed_24h")
    if ssh_failed is None:
        if not any("ssh journalctl" in w for w in warnings):
            warnings.append("ssh failed login count unknown (probe error)")

    if raw.get("reboot_required"):
        warnings.append("reboot required on Chiron (manual, never automatic)")

    check_url = url
    if not check_url:
        hosts = raw.get("caddy_hosts") or []
        dns_hosts = [h for h in hosts if not re.match(r"^https://\d+\.\d+\.\d+\.\d+$", h)]
        check_url = dns_hosts[0] if dns_hosts else (hosts[0] if hosts else None)

    https_result = None
    if check_url:
        https_result = (https_fn or check_stranger_https)(check_url)
        if not https_result.get("ok"):
            warnings.append(f"HTTPS check failed for {check_url}: {https_result}")
    else:
        warnings.append("no HTTPS host configured in Caddyfile")

    return {
        "ok": not warnings,
        "host": host,
        "services": raw.get("services", {}),
        "https": https_result,
        "certs": certs,
        "updates": updates,
        "security_updates": sec_updates,
        "reboot_required": bool(raw.get("reboot_required")),
        "disk_used_pct": raw.get("disk_used_pct", 0.0),
        "disk_free_gb": raw.get("disk_free_gb", 0.0),
        "ssh_failed_24h": ssh_failed,
        "warnings": warnings,
    }


def format_report(report: dict) -> str:
    status = "OK" if report["ok"] else "WARN"
    svcs = ", ".join(f"{k}={v}" for k, v in sorted(report["services"].items()))
    certs = ", ".join(
        f"{k}:{v['days_left']}d" if v.get("days_left") is not None else f"{k}:?"
        for k, v in sorted(report["certs"].items())
    ) or "none"
    https = report.get("https") or {}
    https_s = f"{https.get('code', 'err')} (clean={not https.get('leaks_hint', True)})" if https else "none"
    upd_s = "unknown" if report["updates"] is None else str(report["updates"])
    sec_s = "unknown" if report["security_updates"] is None else str(report["security_updates"])
    ssh_s = "unknown" if report["ssh_failed_24h"] is None else f"{report['ssh_failed_24h']} failed logins in last 24h"
    lines = [
        f"Chiron health [{status}] host={report['host']}",
        f"  services: {svcs}",
        f"  https:    {https_s} ({https.get('url', '-')})",
        f"  certs:    {certs}",
        f"  disk:     {report['disk_used_pct']}% used ({report['disk_free_gb']} GB free)",
        f"  updates:  {upd_s} total, {sec_s} security, reboot_required={report['reboot_required']}",
        f"  ssh_fail: {ssh_s}",
    ]
    for w in report["warnings"]:
        lines.append(f"  WARN: {w}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Daily health check for Chiron (Noobia's Portal).")
    ap.add_argument("--host", default="portal", help="SSH host alias (default: portal)")
    ap.add_argument("--url", default=None, help="Override HTTPS URL to probe for stranger 404")
    ap.add_argument("--json", action="store_true", help="Emit JSON instead of human-readable text")
    args = ap.parse_args(argv)
    try:
        report = check_health(host=args.host, url=args.url)
    except Exception as exc:  # noqa: BLE001
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}))
        else:
            print(f"Chiron health [ERROR]: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_report(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
