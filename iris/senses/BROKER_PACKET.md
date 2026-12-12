# Iris-1 Neo NRP broker packet (T0)

Status: source and offline packet only. No Neo or ESP change has been made by
this packet. Install requires Dushich's independent review of the final source,
manifests and this procedure, followed by a live preflight. Aria installs; Noob
is nearby for the local power/USB stop. No flash, VM load, network listener,
reboot, or inference/harness activation is included.

## Payload

The two pinned manifests are `BROKER_USER_MANIFEST.json` and
`BROKER_ROOT_MANIFEST.json`. `build_broker_packet.py` checks each source SHA-256
and constructs `packet-apply` stage folders under ignored
`iris/private/packet-staging/`. The user packet replaces Neo's relay, watcher,
`irisctl-usb`, and photo converter and adds the broker, client helper and broker
watcher. The root packet replaces only the established
`/usr/local/bin/noob-files`, which `noob-neod.service` invokes. File modes and
hashes are in the manifests. The existing Neo SQLite journal and Nexus sync
copy are retained.

The local protocol is a mode-0600 Unix socket at
`/var/lib/noobia/iris/nrp.sock` inside a mode-0700 directory owned by `noob`.
Only `SUBSCRIBE DURABLE` starts the single ESP upstream connection. The relay
is that durable subscriber; it records raw events in its existing SQLite DB.
`SUBSCRIBE` permits additional local readers. Commands are serialized and IDs
are rewritten on the upstream link, then restored for each client. The broker
reports connects, disconnects, event count, dropped subscriber writes,
oversize lines, command count and timeouts through `BROKER_STATUS` and the
journal. A lost durable subscriber closes the upstream and records a visible
link transition. This does not reconstruct events lost during a USB outage.

## Preflight, before any mutation

1. Establish Neo's current address from the direct Nexus Ethernet link; verify
   pinned SSH host key, model (`/proc/device-tree/model`), OS, hostname, MAC,
   interfaces and Iris USB NCM address against the historical Neo record.
   `10.42.77.28` was verified after Neo restarted on 2026-12-12 and is in the
   contact book; reverify the DHCP lease before installation. Refuse an
   unknown host or a mismatch. Do not copy SSH keys or passwords into Git.
2. Record `free -m`, `df -h /home/noob /var/lib`, CPU temperature and uptime;
   require 256 MiB free after stage and no thermal alarm. Record the current
   `iris-senses-watch.sh`, relay DB counts, Nexus sync timer state, the
   `noob-neod.service` state, `noob-files` owner/mode, `irisctl-usb` path, photo
   converter path, current crontab, and all installed target hashes. Confirm
   the service's sandbox can access `/var/lib/noobia/iris` as `noob`.
3. Check `sudo -n true` for the one root-owned file and any service control.
   If unavailable, pause for a named administrator and revise this packet;
   never wait at a password prompt. Check `python3` with its `sqlite3` module,
   `flock`, `logger`, and the USB endpoint. Do not open a second direct USB client while
   the relay is active.
4. On Nexus run the focused broker/relay/file tests, `git diff --check`,
   `build_broker_packet.py`, and verify source/manifests are the reviewed
   commit. Stage both folders and a hash-pinned copy of
   `common/tools/packet_apply.py` to Neo through the verified SSH route.
   Keep the stage outside the relay database. Compare every staged hash and
   mode with its manifest on Neo before stopping anything.
5. Back up the Neo relay SQLite database with its SQLite backup API (including
   WAL state), save the exact current crontab and target files/modes, and
   record the Nexus copy's row count. Never remove either database.

Read-only preflight on 2026-12-12 found the verified Neo route, active relay
and `noob-neod.service`, one established ESP TCP client, 402 MiB available RAM,
and 27 GiB free disk. The relay database had 12,987 rows (4,892 pending).
`sudo -n true` failed for `noob`; the `sqlite3` command is absent, while Python's
`sqlite3` module works. Installation is blocked until a named administrator
can execute the root packet and its rollback through a reviewed procedure.

## Install / cutover

These are one attended transaction. Use `packet-apply` from the staged,
hash-verified script. State directories are explicit:
`/home/noob/.local/state/noobia/packet-apply` for the user packet and
`/var/lib/noobia/packet-apply-root` for the root packet. Use `--root /`.
Create `/var/lib/noobia/iris` as `noob:noob` mode 0700 before the user packet.

1. Temporarily stop `noob-neod.service`; stop only the identified Iris relay
   watcher and its child collector. Record the cutover time and DB counts in
   the install log. With the collector stopped, a single
   `irisctl-usb --direct ping` may confirm the USB endpoint and VM status.
2. Install the user packet as `noob` and the root packet with `sudo -n`, using
   their pinned stage folders. Both calls must return a complete JSON receipt;
   if either fails, rollback both immediately. Add exactly one
   `@reboot /home/noob/iris-nrp-watch.sh` line to the saved user crontab; keep
   its existing relay watcher line. No other crontab entry changes.

   Set `USER_STAGE` and `ROOT_STAGE` to the verified transferred folders and
   `APPLY` to the verified staged copy of `packet_apply.py`:

   ```sh
   python3 "$APPLY" --state /home/noob/.local/state/noobia/packet-apply \
     install "$USER_STAGE/MANIFEST.json" --from "$USER_STAGE" --root /
   sudo -n python3 "$APPLY" --state /var/lib/noobia/packet-apply-root \
     install "$ROOT_STAGE/MANIFEST.json" --from "$ROOT_STAGE" --root /
   ```

   Expected: each prints `{"ok":true,"packet":"iris-nrp-...",...}`. No
   partial receipt may be treated as success.
3. Start the broker watcher once as `noob` (no reboot). Check the Unix socket
   mode/owner and status locally:

   ```sh
   stat -c '%U %a' /var/lib/noobia/iris/nrp.sock
   python3 /var/lib/noobia/iris/nrp_client.py \
     --socket /var/lib/noobia/iris/nrp.sock request 'NRP/1 probe BROKER_STATUS'
   ```

   Expected: `noob 600` and an `NRP/1 probe OK` JSON reply with
   `upstream:false` before a durable subscriber. Start the relay watcher once.
   Status must then show `durable:1`, `upstream:true`, and one ESP TCP client.
   Restart `noob-neod.service` only after that state is observed.
4. Verify `irisctl-usb ping` through the broker while the relay stays connected;
   verify a harmless camera/mic status read, no VM reset or flash, and stable
   relay DB row counts. Exercise one bounded SD read through `noob-files` and
   one `iris-photo-gif --camera` only if a fresh capture is approved by Noob;
   otherwise verify those clients with an offline fixture and leave the live
   media checks pending. Confirm no direct ESP TCP client remains except the
   broker. Check the Nexus sync timer still follows its previous state and
   the old relay-to-queue pump remains the only delivery path. Record hashes,
   receipt IDs, event IDs, status counters and the end state in forge-db.

## Disable and rollback

Stop `noob-neod.service` and the identified relay and broker watchers and
children. Restore the exact saved crontab (removing only the new broker line).
Run these commands and inspect their JSON receipts for refusal or changed
files:

```sh
sudo -n python3 "$APPLY" --state /var/lib/noobia/packet-apply-root \
  rollback iris-nrp-root-v1 --root /
python3 "$APPLY" --state /home/noob/.local/state/noobia/packet-apply \
  rollback iris-nrp-user-v1 --root /
```

Restore the
preflight file copies only if a receipt could not complete, with hash and mode
checks. Restart the old relay watcher and `noob-neod.service`; verify one
direct collector, its SQLite row count, a bounded status read after it has
reconnected, and unchanged VM status. Keep the broker's journal, packet
receipts, stage and both SQLite databases for diagnosis; no firmware rollback
is needed. No automatic reboot or poweroff is part of recovery.

If the cutover cannot prove one broker connection, a durable relay subscriber,
and the old delivery path intact, rollback in the same attended session.
