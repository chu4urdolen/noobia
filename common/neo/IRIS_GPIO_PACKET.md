# Iris NanoPi GPIO permission repair (2026-12-13)

Scope: one udev rule for `/dev/gpiochip0` on Iris's NanoPi. The rule grants
`root:iris` mode `0660`; no service restart or firmware change. Aria installs
after Dushich review while Tom attends the H0 LED test.

## Payload and preflight

- Source: `common/neo/tools/71-noob-gpio.rules`, mode 0644, SHA-256
  `ce3915b37b55ff5aceb65447e480b2194380579895ae62cba7a2563771236ecf`.
- Target: `/etc/udev/rules.d/71-noob-gpio.rules`, root:root, mode 0644.
- Expected old target SHA-256:
  `2f6af0fc643a571a36f03b018aa67d791865b89e8c800aecd5555f9efb2475ce`.
- Reach Iris by the pinned reverse tunnel:
  `ssh -p 2222 -o HostKeyAlias=10.42.77.28 iris@127.0.0.1`.
- Before copying, check `hostname` = `nanopineo`, `id -u` = `1000`,
  `getent group iris` succeeds, `sudo -n true` succeeds, `systemctl is-active
  noob-neod.service` = `active`, and target hash matches the old SHA above.
  Verify `/dev/gpiochip0` exists and currently reports `660 root:root`.
  Verify `udevadm trigger --help` lists `--sysname-match` on the target.

## Install

1. Copy the payload over the pinned tunnel to
   `/home/iris/.local/state/iris-gpio-rule-2026-12-13/71-noob-gpio.rules.new`.
   Create that directory mode 0700. Check the staged SHA and mode 0644.
2. Copy the original target to the same directory as
   `71-noob-gpio.rules.before` and verify its SHA matches the preflight.
3. On Iris, `sudo -n install -o root -g root -m 0644` the staged file to
   `/etc/udev/rules.d/71-noob-gpio.rules`. Verify the installed SHA.
4. Run `sudo -n udevadm control --reload-rules`, then
   `sudo -n udevadm trigger --action=change --subsystem-match=gpio
   --sysname-match=gpiochip0 --settle`; run `sudo -n udevadm settle --timeout=10`.

## Verify and stop

`stat -c '%a %U:%G' /dev/gpiochip0` must report `660 root:iris`.
`systemctl is-active noob-neod.service` must still report `active`.
Have Tom confirm readiness before retrying one NanoPi header LED through
Iris's NRP route, then turn it off. A successful response and observed light
complete H0 GPIO verification. If the device group stays `root`, stop and
diagnose the rule; do not broaden permissions with `chmod 666`.

## Disable and rollback

Stop sending GPIO commands. Restore the saved old rule with
`sudo -n install -o root -g root -m 0644`, verify its old SHA, reload rules,
trigger the same GPIO change event and settle. `/dev/gpiochip0` should return
to `660 root:root`; the daemon stays running but cannot access GPIO. Preserve
the backup and install record under Iris's private state directory for review.
