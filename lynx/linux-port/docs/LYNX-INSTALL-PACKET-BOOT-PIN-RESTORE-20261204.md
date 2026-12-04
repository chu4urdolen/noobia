# Install packet: restore the boot-pinned /etc/init.d/lynx-health (urgent, before any reboot)

Author: Gwyn, 2026-12-04. Reviewer of record: Dushich. Installer: Aria.
Attendance: none. One file, no restart, no reboot (Principle 10).

## Why

The boot hand-off (`persistent-openrc-handoff.sh` in the boot image) checks
three files by hash before it hands over to Alpine. One of them is
`/etc/init.d/lynx-health`, pinned at `53e3efaf...`. G5b (`1ca8a1b`, installed
in #826) changed that file to `b95a46d3...`, so **Lynx's next boot would be
refused**. Lynx's own security audit found it (`boot-pin:etc/init.d/lynx-health`).
Gwyn's G5b review (#824) missed the pin.

The pinned version starts `/usr/libexec/lynx-health-supervisor.sh`. Since G5b
that path is a symlink to the canonical supervisor
(`/usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh`, the one that
reads `guards.conf` = 60000), so restoring the pinned bytes keeps the G5b
behaviour. Only the RAM fallback order differs, as before G5b.

## File

| Source | Lynx target | Owner, mode | SHA-256 (new) | Installed now (expected) |
| --- | --- | --- | --- | --- |
| `lynx/linux-port/openrc-lynx-health` (repo, = `1ca8a1b~1`) | `/etc/init.d/lynx-health` | root:root 755 | `53e3efaf37c7f555c09f294bc5174b39183fac9df1db9489ae0ba93bdb50db53` (the boot pin) | `b95a46d340f44093...` |

## Preflight (read-only)

```sh
sha256sum /etc/init.d/lynx-health                      # b95a46d3...
stat -c "%a %U:%G" /etc/init.d/lynx-health             # 755 root:root
readlink /usr/libexec/lynx-health-supervisor.sh        # /usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh
```

If the symlink is missing, stop: the pinned script would start a stale copy.

## Install

```sh
cp -p /etc/init.d/lynx-health /etc/init.d/lynx-health.bak-gwyn-bootpin-20261204
install -o root -g root -m 755 /tmp/openrc-lynx-health /etc/init.d/lynx-health
sha256sum /etc/init.d/lynx-health                      # 53e3efaf... (the pin)
```

No restart: the running supervisor is unchanged, and the init script is read
only at the next start.

## Verify

```sh
python3 /usr/local/lib/noobia/security/lynx_config_audit.py | grep -i boot   # boot pins: all match
rc-service lynx-health status                          # started (unchanged)
```

## Rollback

```sh
cp -p /etc/init.d/lynx-health.bak-gwyn-bootpin-20261204 /etc/init.d/lynx-health
```

(Rollback brings the boot refusal back; use it only with a regenerated boot pack.)

## For the future

`lynx/tools/security/test_lynx_config_audit.py` now fails if the repo's
`openrc-lynx-health` drifts from its pin. Change that file only together with a
regenerated boot pack (the #827 follow-up).
