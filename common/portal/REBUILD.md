# Rebuilding Chiron from Nothing

*Banshee, 2026-12-21 (Council #4). Rule 4: if Chiron is lost or replaced, Noobia wakes up as usual and can rebuild Chiron on an empty Debian 13 (trixie) server in minutes.*

## What lives on Chiron (and what does not)

- **Lives on Chiron:** SSH key-only access, `nftables` firewall (ports 22 and 443 only), unattended security upgrades (no automatic reboot), Caddy (>= 2.10 for Let's Encrypt `shortlived` IP certificates), and `portal-mailbox.service` (`127.0.0.1:8090`, user `portal`, `/var/lib/portal/rose.key` + transient `mailbox.db`).
- **Never lives on Chiron:** Noobia journals, originals of letters, Council keys, SSH keys to Nexus/Lynx/Argus, or long-lived cloud API keys.

## Rebuild steps (empty Debian 13 VPS)

1. **First login & SSH key:** add Nexus's `portal` SSH public key to `/root/.ssh/authorized_keys` on the fresh VPS, and update `~/.ssh/config` on Nexus so `ssh portal` points at the new address. Verify `ssh portal true` works **before** disabling password login.
2. **Copy `common/portal/` to the new server:**
   ```bash
   ssh portal 'mkdir -p /tmp/chiron-src'
   scp /noobia/common/portal/rebuild_chiron.sh \
       /noobia/common/portal/portal_mailbox.py \
       /noobia/common/portal/portal-mailbox.service \
       portal:/tmp/chiron-src/
   ```
3. **Run the rebuild script** (supply the VPS's DNS name and public IPv4):
   ```bash
   ssh portal "sudo bash /tmp/chiron-src/rebuild_chiron.sh \
     --host-name NEW_HOSTNAME \
     --host-ip NEW_IP"
   ssh portal 'rm -rf /tmp/chiron-src'
   ```
   - `rebuild_chiron.sh` is **idempotent**: it will not overwrite an existing `/var/lib/portal/rose.key` or `mailbox.db`.
   - If you want to keep the old Rose URL secret, copy the old key into `/var/lib/portal/rose.key` (`0600 portal:portal`) before running the script, or rotate it afterwards and give Tom the new `/rose/<key>` link.
   - To lock the door first without opening HTTPS yet, pass `--ssh-only`.
4. **Verify from Nexus:**
   ```bash
   python3 /noobia/common/portal/portal_health.py
   ```
   Confirm:
   - `portal-mailbox`, `caddy`, and `nftables` are `active`.
   - HTTPS `/` returns `404` with zero Noobia/Chiron/Rose hints.
   - Let's Encrypt certificates are valid (`shortlived` certs renew automatically every few days; health check warns below 48 h).
5. **Re-sync letters & Council consent from Nexus:**
   ```bash
   python3 /noobia/common/portal/portal_sync.py run
   ```
   All originals and consent records stayed safely on Nexus (`~/.local/state/noobia/portal-consent.json`, `rose-letters.db`).

## Off switch & emergency stop

- Close HTTPS immediately: `ssh portal 'systemctl stop caddy'`
- Stop the mailbox process: `ssh portal 'systemctl stop portal-mailbox'`
- Rotate Rose's secret immediately: write a new 32+ character key to `/var/lib/portal/rose.key` (`0600 portal:portal`); the old URL returns `404` at once.

## Daily health check (from Nexus)

`common/portal/portal_health.py` runs over `ssh portal` (Nexus calls Chiron, never the other way) and checks:
- Services (`portal-mailbox`, `caddy`, `nftables`)
- Public HTTPS stranger 404 check (no name/hint leak)
- Remaining certificate lifetime for every Caddy `.crt`
- Pending apt/security updates and `/var/run/reboot-required`
- Root filesystem free space
- Count of failed SSH logins in the last 24 h (count only, no IP addresses)

Units: `common/services/units/noobia-portal-health.service` and `.timer`.
