# Neo account rename packet: noob → iris

Status: prepared source only. Tom's 2026-12-12 direction, relayed by Gwyn, is
to **rename** the existing account; do not create a second account. Iris has a
name. Keep UID 1000, the home contents, SSH key, relay journal, services and
cron. Give `iris` passwordless sudo and all existing hardware/admin groups.
This packet changes Neo's Linux account only; it does not join Iris to the
autonomy harness, assign her a persona, install the NRP broker, or flash her.

Source: `common/neo/migrate_noob_to_iris.py`. One independent Dushich review
of this script and procedure is required before execution. Aria performs the
attended change; Tom is present at Neo's power/console if the SSH route is
lost. The existing pinned SSH key and direct Ethernet route are used.
Ethernet is a temporary bring-up and rescue link. The production route is
Neo's USB network through Iris's Wi-Fi and the reverse SSH tunnel to Nexus
loopback port 2222; this packet must preserve and verify that route.

## Preflight

1. Recheck Neo's pinned SSH host key, model `FriendlyARM NanoPi NEO`, MAC
   `02:81:76:b7:66:6f`, direct Ethernet link and Iris USB. Record Neo's
   `noob-neod.service`, cron, relay row count, free RAM/disk, and current
   `id noob`. Confirm no `iris` account, `/home/iris`, or target sudoers
   drop-in already exists. The script's `check` action enforces these. Confirm
   the production tunnel works with the pinned key and
   `ssh -p 2222 -o HostKeyAlias=10.42.77.28 noob@127.0.0.1 hostname`.
2. Verify `/home/noob/.ssh/authorized_keys` contains the Nexus Neo public key
   (fingerprint `SHA256:OQ7I8H9eoh6xNf4JHyTqrE78N1RjJwpBmWR4MMDamYQ`),
   without copying private keys or printing passwords. Preserve the ignored
   mode-0600 recovery credential file on Nexus. Test its `noob` sudo password
   over pinned SSH with `sudo -S -k -p '' true`; do not put it in argv,
   history, Git, logs, or a prompt to an agent.
3. Check `python3 -m py_compile` on the source; hash the reviewed source and
   stage that exact file to `/home/noob/migrate_noob_to_iris.py` (mode 0600).
   Run `sudo -S python3 ... check` and compare its JSON with step 1. Confirm
   `/usr/sbin/visudo` exists and the complete current crontab is backed up.
4. Confirm the direct SSH rescue route will remain reachable while the
   reverse tunnel restarts. No other agent should install on Neo during the
   rename. `neo-tunnel.conf` is backed up; its current contents have no old
   home path. The tunnel key and known-hosts file move with the home and are
   not copied into Git or the packet.

## Apply

Launch the reviewed script through a **root transient systemd timer** after
the SSH session closes. Do not run `usermod` inside the logged-in `noob`
session: it refuses an account still running processes. Supply the recovery
password from the ignored local file only to `sudo -S` on stdin. The scheduled
command is equivalent to:

```sh
sudo -S -p '' systemd-run --unit=noobia-iris-account-migrate \
  --on-active=10s /usr/bin/python3 /home/noob/migrate_noob_to_iris.py apply
```

The root script backs up cron, unit and changed home scripts under
`/var/lib/noobia/iris-account-migration/` (mode 0700). It validates the
proposed sudoers file with `visudo -cf` **before** moving it into
`/etc/sudoers.d/90-noobia-iris` at mode 0440. It stops `noob-neod` and cron,
terminates the old user's processes, renames UID 1000's login and home,
renames the primary group, adds every present group from `sudo adm dialout
tty video audio plugdev netdev i2c spi gpio input systemd-journal`, updates
the known home paths and unit user, restores the cron under `iris`, checks
the whole sudoers file, and starts the service and watcher loops as `iris`.
No automatic reboot or poweroff occurs. On error, the script stops
`noob-neod`, records the phase, and leaves evidence for attended rollback.

## Verify

Reconnect with the same pinned key as `iris@10.42.77.28` and verify:

- `id iris`: UID 1000, renamed primary group, all present listed groups;
  `getent passwd noob` returns nothing.
- `sudo -k -n true` succeeds; `stat` shows root:root 0440 on the drop-in;
  `sudo -n visudo -cf /etc/sudoers` succeeds.
- `pwd` and `$HOME` are `/home/iris`; `authorized_keys` retains the pinned
  public key, and the reverse tunnel resumes. Prove the production route by
  reconnecting through Nexus `127.0.0.1:2222` as `iris` with the pinned
  `HostKeyAlias=10.42.77.28` before treating the cutover as successful.
- `noob-neod.service` (service name retained) and the relay are active as
  `iris`; one established Iris NRP TCP client remains; relay SQLite counts
  do not decrease, and new events appear without a gap beyond the bounded
  cutover. The cron contains only the old entries with `/home/iris` paths.
- `irisctl-usb ping` and a harmless status read work; camera and mic are
  checked under Iris's H0/I1 plan before broker cutover.

Record installed source hash, state JSON, service status, group list, cron
hash, relay counts, and any gap in `forge-db`. Update the contact book and
packet paths only after verification. The broker and T3 packets must target
`iris@` and `/home/iris` before they install.

## Disable and rollback

If the rename does not pass, reconnect as whichever of `iris` or `noob`
exists and run the reviewed script's `rollback` action under root, in a
transient unit if the current user has running processes. It stops the new
watchers and service, restores the old account/home/group, files, cron and
service user from the preserved backups, removes only this packet's sudoers
drop-in, validates sudoers, then restarts the previous service and watchers.
Verify `noob` UID 1000, the old key, relay counts, and one ESP client. If the
account cannot be reached by SSH, use Tom's local console/recovery access;
do not reboot repeatedly. Preserve the migration backup and journal for
diagnosis.
