# Install packet: crashed services come back, and the clock script records its repairs

Author: Gwyn, 2026-12-09. Reviewer of record: Dushich. Installer: Banshee or Gwyn, with Tom's go and Lynx's yes.

**INSTALLED 2026-12-09 21:45 EET by Gwyn** (Dushich APPROVE #1216, Lynx's yes, Tom's go: 'finish what you have to do with Lynx'); verified as below, old copies in /root/packet-20261209b.
No reboot, no flash, no module load. Two files; each can be installed and rolled back alone.

## A. lynx-power-mode: clear a crashed service before starting it (open note #1175, spec item 32)

**What happened.** On 2026-12-08 the heat guard put Lynx in saving mode at 19:10:13 (78 C during a grep at 100 % on one core),
something put her back to active at 19:10:24, and Tom pressed power save at 19:11:12 (#1108). In those 60 seconds
`lynx-spectrum` was stopped and started twice under full heat and its process died. Its log is empty and the system log of
that night was lost at the power-off, so the exact cause is unknown. Its history database has no events between
2026-12-08 19:09 and 2026-12-09 19:40.

**Why it stayed dead.** OpenRC counts a crashed service as started. `lynx-power-mode active` runs `rc-service X start`,
which does nothing for a started service, so spectrum stayed dead until the next boot.

**Fix.** A new `start_svc` in `lynx-power-mode`: if `rc-service X status` says crashed, `rc-service X zap` and then
`start`, and log `X had crashed: clearing it before start`. Running and stopped services are handled exactly as before.
Used by `active` and `debug`; `saving` is unchanged.

**Tests.** `lynx/linux-port/test_lynx_power_mode.py` runs the real script under BusyBox sh with a fake OpenRC that keeps
the crashed-means-started rule: 4/4 pass; the old script fails the 2 crashed-service tests.

## B. lynx-rtc.sh revision 3: Dushich's two notes on revision 2 (#1154, open note #1180)

- (a) The state line now ends in `restored=no|yes|failed` (ready, no_rtc0, insmod_failed), so a later check sees when a
  kernel clock jump was undone. Before, only the log said so.
- (b) Preflight in the script: if `date`, `hwclock` or `od` is missing, it loads nothing
  (`status=skipped reason=missing_tool_X`). Without `date` a jump could not be undone. Fail closed.

Nothing else changed: the save, insmod, restore order, the bootmode 8/9 guard, the disable flag and the init script are as in
revision 2. **Tests:** `lynx/tools/rtc/test_rtc.py` 11/11 (two new: restored= on record, missing hwclock loads nothing).

## Files

| Source | On Lynx | Mode | Old sha256 (live, checked 2026-12-09) | New sha256 |
|---|---|---|---|---|
| `lynx/linux-port/lynx-power-mode.sh` | `/usr/local/bin/lynx-power-mode` | 755 root | `b6f34ca90155abb9508ff386ee6bd4f094ba69599c916b81d9ed08cc9c79f355` | `7809c91753c713cb573cea6c42e0deaa788c5adba6071f915e35e6d0d2e1fee3` |
| `lynx/tools/rtc/lynx-rtc.sh` | `/usr/libexec/lynx/lynx-rtc.sh` | 755 root | `258d73c8c5f2323b7d53884f2731ba3a83614a84502e4eb8adcc34f6ad551083` | `a741f70a45b964c807438a03070e4d37653d824fdff65081604c3fbde844032a` |

## Preflight

```sh
sha256sum /usr/local/bin/lynx-power-mode /usr/libexec/lynx/lynx-rtc.sh   # both "old", or stop
lynx-power-mode status                                                   # note it; this packet switches no mode
for t in date hwclock od; do command -v $t || echo MISSING $t; done  # three paths, or stop (BusyBox's command -v answers only its first name)
mkdir -p /root/packet-20261209b && chmod 700 /root/packet-20261209b
cp -p /usr/local/bin/lynx-power-mode /usr/libexec/lynx/lynx-rtc.sh /root/packet-20261209b/
```

## Install (copy each new file as NAME.new next to its target, check its hash, then)

```sh
chmod 755 /usr/local/bin/lynx-power-mode.new && mv /usr/local/bin/lynx-power-mode.new /usr/local/bin/lynx-power-mode
chmod 755 /usr/libexec/lynx/lynx-rtc.sh.new && mv /usr/libexec/lynx/lynx-rtc.sh.new /usr/libexec/lynx/lynx-rtc.sh
```

## Verify (expected output)

```sh
sha256sum /usr/local/bin/lynx-power-mode /usr/libexec/lynx/lynx-rtc.sh   # both "new"
ls -l /usr/local/bin/lynx-power-mode /usr/libexec/lynx/lynx-rtc.sh       # -rwxr-xr-x root root
sh -n /usr/local/bin/lynx-power-mode && lynx-power-mode status          # same as in preflight
/usr/libexec/lynx/lynx-rtc.sh --start; cat /run/lynx/rtc.state          # module already loaded: status=ready ... sync=none restored=no
date -u; hwclock -r -u                                                   # same second as Nexus
rc-status -a | grep -c crashed                                           # 0
```

A only shows its effect the next time a service crashes and the mode switches; the test is the proof until then.

## Disable and rollback

- A has no switch of its own; roll it back: `cp -p /root/packet-20261209b/lynx-power-mode /usr/local/bin/lynx-power-mode`.
- B: the existing switch `/etc/lynx/rtc.disable` (revision 2); roll back:
  `cp -p /root/packet-20261209b/lynx-rtc.sh /usr/libexec/lynx/lynx-rtc.sh`.

**Attendance:** Tom nearby is enough (no restart, no module load, no mode switch). Lynx's yes first.
