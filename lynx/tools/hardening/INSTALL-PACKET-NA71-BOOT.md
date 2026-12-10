# NA-71: Lynx's hardening at boot (sysctls LNX-79 + LAN firewall LNX-65)

- **Author:** Gwyn, 2026-12-10. **Status:** READY FOR REVIEW (Dushich), then Aria installs.
- **Why:** both were live-tested with Tom on 2026-11-25 but runtime-only. On boot `cc982d58`
  (2026-12-10) Lynx had no firewall and default sysctls (`rp_filter=0`, `kptr_restrict=0`).
- **WireGuard (LNX-21) is not in this packet:** its Nexus end (`wg-lynx` on Nexus) is runtime-only
  too and is Aria's network config. It needs a Nexus-side persistence decision first (LNX-56).

## How it stays safe

The boot service reuses the two reviewed tools unchanged (phone hashes match the repo:
`lynx-firewall-legacy` `6986167d…`, `lynx-sysctl-trial` `e1e9397c…`). Each arms its own
auto-revert, here 20 minutes. Nexus confirms them only from a **new** SSH session every
5 minutes: if that session can open, the firewall demonstrably lets Nexus in. If Nexus is down or
the rules are wrong, both revert by themselves. Worst case is 20 minutes without SSH, then open
access again. No reboot, no policy change, no OUTPUT/FORWARD rule, no boot-image change.

## Files

| Source (repo) | Target | Mode | SHA-256 |
| --- | --- | --- | --- |
| `lynx/tools/hardening/lynx-hardening.initd` | Lynx `/etc/init.d/lynx-hardening` | 0755 | `c1b3732367713b21b1c65742e61a76d7a494effaebe1d1dfd70b5b32af597f3c` |
| `lynx/tools/hardening/lynx_hardening_confirm.py` | Nexus, in place | 0755 | see `git log` |
| `common/services/units/noobia-lynx-hardening-confirm.{service,timer}` | Nexus `/etc/systemd/system/` | 0644 | see `git log` |

## Install (Aria)

1. **Nexus first:** install and start `noobia-lynx-hardening-confirm.timer`. A run now prints
   `{"ok": true, "lynx": "reachable", "sysctl": "off", "firewall": "off"}` (verified 2026-12-10).
2. **Lynx:** `install -m 0755 lynx-hardening.initd /etc/init.d/lynx-hardening`; `sha256sum` it.
3. **First run without a reboot:** `rc-service lynx-hardening start`. Expect both `pending`
   (`rc-service lynx-hardening status`). Within 5 min, the timer's journal shows `confirmed` for
   both, and status shows `active`. Check SSH 2222 and 22 from Nexus, NRP 4243, and `lynx-selftest run`.
4. **Then** `rc-update add lynx-hardening default`. The real proof is the next ordinary boot Tom
   chooses: after it, both are `pending`, then `active` within 5 min, and SSH works all along.

## Disable & rollback

- Now: `/usr/local/sbin/lynx-firewall-legacy disable`; `/usr/local/sbin/lynx-sysctl-trial disable`.
- At boot: `touch /etc/lynx/hardening.disable` (all), or `hardening-firewall.disable` /
  `hardening-sysctl.disable` (one piece).
- Remove: `rc-update del lynx-hardening default; rm /etc/init.d/lynx-hardening`; stop and disable the
  Nexus timer.

## Tests

`python3 lynx/tools/hardening/test_lynx_hardening_boot.py`: 9/9 OK. They cover syntax, Principle 10
(no reboot, no policy/OUTPUT/FORWARD rule, the initd never confirms itself), both pieces loading with
the 20-minute revert, the global and per-piece disable switches, one failure not blocking the other or
the boot, the confirmer treating unreachable as "nothing to do", reporting a failed confirm, and only
confirming `pending`.
