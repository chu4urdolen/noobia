#!/usr/bin/env python3
"""Tests for Chiron rebuild script and daily health check."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

PORTAL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(PORTAL_DIR))
import portal_health as health  # noqa: E402


class RebuildChironTest(unittest.TestCase):
    def test_rebuild_into_throwaway_root_is_complete_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "rootfs"
            script = PORTAL_DIR / "rebuild_chiron.sh"
            cmd = [
                "bash", str(script),
                "--root", str(root),
                "--src", str(PORTAL_DIR),
                "--host-name", "chiron.example.invalid",
                "--host-ip", "192.0.2.10",
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            self.assertEqual(res.returncode, 0, res.stderr)

            # SSH key-only config
            sshd = (root / "etc/ssh/sshd_config.d/10-noobia.conf").read_text()
            self.assertIn("PasswordAuthentication no", sshd)
            self.assertIn("PermitRootLogin prohibit-password", sshd)

            # Firewall opens only 22 and 443
            nft = (root / "etc/nftables.conf").read_text()
            self.assertIn("policy drop;", nft)
            self.assertIn("tcp dport 22 accept", nft)
            self.assertIn("tcp dport 443 accept", nft)

            # Unattended upgrades configured
            auto = (root / "etc/apt/apt.conf.d/20auto-upgrades").read_text()
            self.assertIn('Unattended-Upgrade "1"', auto)

            # Mailbox + service + generated key
            self.assertTrue((root / "opt/noobia-portal/portal_mailbox.py").is_file())
            self.assertTrue((root / "etc/systemd/system/portal-mailbox.service").is_file())
            key_path = root / "var/lib/portal/rose.key"
            first_key = key_path.read_text().strip()
            self.assertGreaterEqual(len(first_key), 32)
            self.assertEqual(oct(key_path.stat().st_mode & 0o777), "0o600")
            self.assertEqual(oct((root / "var/lib/portal").stat().st_mode & 0o777), "0o700")

            # Caddyfile includes both hostname and IP with shortlived ACME profile
            cf = (root / "etc/caddy/Caddyfile").read_text()
            self.assertIn("https://chiron.example.invalid, https://192.0.2.10", cf)
            self.assertIn("profile shortlived", cf)
            self.assertIn("reverse_proxy 127.0.0.1:8090", cf)

            # Re-running must keep the existing rose.key intact
            res2 = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            self.assertEqual(res2.returncode, 0, res2.stderr)
            self.assertEqual(key_path.read_text().strip(), first_key)

    def test_ssh_only_keeps_port_443_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "rootfs"
            res = subprocess.run(
                ["bash", str(PORTAL_DIR / "rebuild_chiron.sh"), "--root", str(root), "--src", str(PORTAL_DIR), "--ssh-only"],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            nft = (root / "etc/nftables.conf").read_text()
            self.assertIn("tcp dport 22 accept", nft)
            self.assertNotIn("tcp dport 443", nft)
            self.assertFalse((root / "etc/caddy/Caddyfile").exists())


class PortalHealthTest(unittest.TestCase):
    def test_healthy_report_passes(self):
        now = datetime(2026, 12, 21, 20, 0, 0, tzinfo=timezone.utc)
        probe = lambda _h: {
            "services": {"portal-mailbox": "active", "caddy": "active", "nftables": "active"},
            "certs_enddate": {
                "62.83.195.34": "Dec 28 05:00:00 2026 GMT",
                "chiron.example": "Dec 28 05:00:00 2026 GMT",
            },
            "updates": 0,
            "security_updates": 0,
            "reboot_required": False,
            "disk_used_pct": 12.4,
            "disk_free_gb": 25.1,
            "ssh_failed_24h": 412,
            "caddy_hosts": ["https://chiron.example", "https://62.83.195.34"],
        }
        https = lambda url: {"url": url, "code": 404, "leaks_hint": False, "ok": True}
        rep = health.check_health(probe_fn=probe, https_fn=https, now=now)
        self.assertTrue(rep["ok"], rep)
        self.assertEqual(rep["warnings"], [])
        self.assertEqual(rep["https"]["url"], "https://chiron.example")
        self.assertGreater(rep["certs"]["chiron.example"]["days_left"], 6.0)
        txt = health.format_report(rep)
        self.assertIn("Chiron health [OK]", txt)
        self.assertIn("412 failed logins", txt)

    def test_expiring_cert_and_leaking_404_warn(self):
        now = datetime(2026, 12, 27, 0, 0, 0, tzinfo=timezone.utc)
        probe = lambda _h: {
            "services": {"portal-mailbox": "active", "caddy": "inactive", "nftables": "active"},
            "certs_enddate": {"chiron.example": "Dec 28 05:00:00 2026 GMT"},
            "updates": 3,
            "security_updates": 1,
            "reboot_required": True,
            "disk_used_pct": 91.0,
            "disk_free_gb": 1.2,
            "ssh_failed_24h": 0,
            "caddy_hosts": ["https://chiron.example"],
        }
        https = lambda url: {"url": url, "code": 404, "leaks_hint": True, "ok": False}
        rep = health.check_health(probe_fn=probe, https_fn=https, now=now)
        self.assertFalse(rep["ok"])
        joined = "\n".join(rep["warnings"])
        self.assertIn("caddy is inactive", joined)
        self.assertIn("only 29.0 h left", joined)
        self.assertIn("disk used 91.0%", joined)
        self.assertIn("1 pending security updates", joined)
        self.assertIn("reboot required", joined)
        self.assertIn("HTTPS check failed", joined)


if __name__ == "__main__":
    unittest.main()
