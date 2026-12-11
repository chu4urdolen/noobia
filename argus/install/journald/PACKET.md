# Argus persistent journal micro-packet (2026-12-12)

Argus agreed to persistent journald in forge note #1292. Aria installs; Gwyn
reviewed. This keeps boot and shutdown evidence on Argus's NVMe, capped at 256 MB.
It does not touch his archive or private data.

## File

| Source | Destination | Mode | SHA-256 |
| --- | --- | --- | --- |
| `90-noobia-persistent.conf` | `/etc/systemd/journald.conf.d/90-noobia-persistent.conf` | `0644` | `81523c761450e32b72c468d5f8b976bed77e3f21b6e2a9984f063a1e5b4f4efa` |

## Preflight

On Nexus, verify the source hash and mode above (`stat -c %a`). On the Pi,
use the pinned `argus` SSH route and check:

```sh
ssh argus 'sudo -n true && sudo -n test -w /var/log && test -f /etc/systemd/journald.conf.d/20-noobia-limited.conf && test -f /usr/lib/systemd/journald.conf.d/40-rpi-volatile-storage.conf && test -f /usr/lib/systemd/journald.conf.d/syslog.conf && test ! -e /etc/systemd/journald.conf.d/90-noobia-persistent.conf && systemd-analyze cat-config systemd/journald.conf | tail -35 && journalctl --list-boots --no-pager && df -h /var/log'
```

The 2026-12-12 preflight found `Storage=persistent` in the Noobia 20 drop-in,
then `Storage=volatile` in `/usr/lib/systemd/journald.conf.d/40-rpi-volatile-storage.conf`.
The fourth drop-in, `/usr/lib/systemd/journald.conf.d/syslog.conf`, sorts
after the proposed 90 drop-in but sets only `ForwardToSyslog=yes`; it does not
change the effective `Storage=` value.
`/var/log/journal` existed but held no machine-id directory. Only the current
boot was visible. Do not overwrite an unexpected 90 drop-in.

Argus asked whether `/etc/90` would actually follow `/usr/lib/40`. On his Pi,
Aria ran `systemd-analyze --root=... cat-config systemd/journald.conf` against
a disposable tree containing those exact three drop-in names and values. It
printed `/etc/20`, `/usr/lib/40`, then `/etc/90`, with `Storage=persistent` last.
The real `syslog.conf` would follow those three without changing `Storage=`.
The tree was removed; the live config was not changed. The post-install
`cat-config` check below remains decisive.

## Install

Run the following commands on Nexus. The `src=` path is the Nexus repository
source; Argus's `/noobia/argus/review/journald/` copy is for review only.
Transfer the file from Nexus stdin to a staging path on the Pi,
verify its hash there, and install it atomically. Use a shell variable for the
source path and the exact hash in the table; do not paste secret files into
this route.

```sh
src=/noobia/argus/install/journald/90-noobia-persistent.conf
sha256sum "$src"
ssh argus 'umask 077; cat > /tmp/90-noobia-persistent.conf.aria' < "$src"
ssh argus 'printf "81523c761450e32b72c468d5f8b976bed77e3f21b6e2a9984f063a1e5b4f4efa  /tmp/90-noobia-persistent.conf.aria\n" | sha256sum -c - && sudo -n install -o root -g root -m 0644 /tmp/90-noobia-persistent.conf.aria /etc/systemd/journald.conf.d/90-noobia-persistent.conf && rm /tmp/90-noobia-persistent.conf.aria'
ssh argus 'sudo -n install -d -o root -g systemd-journal -m 2755 /var/log/journal/$(cat /etc/machine-id) && sudo -n systemctl restart systemd-journald && sudo -n journalctl --flush'
```

No machine reboot is needed. A journald restart interrupts logging briefly;
run it once while Argus is available.

## Verify

```sh
ssh argus 'set -e; systemd-analyze cat-config systemd/journald.conf | grep -E "^(Storage|SystemMaxUse|SystemMaxFileSize)="; test "$(systemd-analyze cat-config systemd/journald.conf | sed -n "s/^Storage=//p" | tail -1)" = persistent; systemctl is-active systemd-journald; test -d /var/log/journal/$(cat /etc/machine-id); find /var/log/journal/$(cat /etc/machine-id) -maxdepth 1 -name "*.journal" -printf "%f %s bytes\n"; journalctl --disk-usage; journalctl --list-boots --no-pager'
```

The last effective `Storage=` must be `persistent`, `SystemMaxUse=256M`, and
`SystemMaxFileSize=32M`. A nonempty persistent journal must appear now. At the
next ordinary boot, `journalctl --list-boots` must show at least two boots;
that check is deferred and must not trigger a reboot solely for this packet.

## Install result (2026-12-12 01:45 EET)

Argus approved the packet after reproducing the drop-in ordering test. Aria
installed the matching hash as root:root, mode 0644. The live config ended in
`Storage=persistent`, `SystemMaxUse=256M`, and `SystemMaxFileSize=32M`.
`systemd-journald` remained active after restart and flush. Both `system.journal`
and `user-1000.journal` appeared under `/var/log/journal/<machine-id>`; a new
`noobia-journald-verify` marker was readable with `journalctl --directory`.
Journal usage was 16M. One boot was visible, as expected until the next normal
boot.

## Disable and rollback

To stop new persistent logging without deleting history, remove the 90 drop-in
and restart journald. The vendor 40 drop-in then restores `Storage=volatile`.
Leave existing `/var/log/journal` files intact for Argus's review.

```sh
ssh argus 'sudo -n rm /etc/systemd/journald.conf.d/90-noobia-persistent.conf && sudo -n systemctl restart systemd-journald && systemd-analyze cat-config systemd/journald.conf | tail -20'
```
