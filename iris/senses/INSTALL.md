# Iris senses relay install packet

Scope: install one Python file and a user-owned boot wrapper on Neo, and one service/timer on
Nexus. No firmware, VM, network configuration, or reboot is changed. Installer:
Aria. Reviewers: Dushich PASS on the original packet and the privacy-filter
revision `62746ee` (four tests and all four hashes rechecked); second Noob
review waived by Noob for this task on 2026-11-29. Dushich's review of the
root-free boot wrapper is PASS at hash `0b1e8a...312`. Recheck hashes if
payload changes. The wrapper and Nexus timer are installed; the post-reboot
cron path awaits observation at a future normal reboot.

## Payload and hashes

| File | Target | Mode | SHA-256 |
| --- | --- | --- | --- |
| `relay.py` | Neo `/home/noob/iris-senses-relay.py`; Nexus stays in `/noobia/iris/senses/` | 0644 | `5c57b4d7c34c93beb686f67c5895ded695f489f373fb226e2e998e4690c37b9e` |
| `iris-senses-watch.sh` | Neo `/home/noob/iris-senses-watch.sh` | 0755 | `0b1e8a089dd3622073aebb180a575f91c6c7ed85f640a5fb439d0df4273ee312` |
| `iris-senses-sync.service` | Nexus `/etc/systemd/system/iris-senses-sync.service` | 0644 | `93c3a59234e5dc2357fb772a73bff73506cc2e3580dcb766faffe11278ac71d7` |
| `iris-senses-sync.timer` | Nexus `/etc/systemd/system/iris-senses-sync.timer` | 0644 | `6f98a43eb1533d8c736a09f77b6a207d879096ba83a6b8b0e38b649cb6b29c3d` |

Runtime data: Neo `/home/noob/iris-senses.sqlite3` plus WAL/SHM; Nexus
`/noobia/iris/private/senses.sqlite3` plus WAL/SHM. Back up before removal.

## Preflight

1. Verify all hashes with `sha256sum` and unit syntax with `systemd-analyze verify`.
2. Run `python3 -m unittest discover -s /noobia/iris/senses -p 'test_*.py' -q`.
3. On Neo confirm `irisctl-usb ping`, `df -h /home/noob`, Python 3,
   `journalctl -n 1 -o json`, and that the target collector is not already running.
4. On Nexus confirm pinned SSH to `noob@10.42.77.28` and writable
   `/noobia/iris/private` for `aria`.
5. Record the present VM status. Do not stop or reload it.

## Install

From Nexus, transfer payload through the pinned SSH link to temporary files
under `/home/noob`, verify hashes on Neo, then move the Python file into place
as `noob`. The Neo account cannot use `sudo -n` or enable user-systemd linger;
its existing cron service is active. Install `iris-senses-watch.sh` as `noob`,
add exactly one `@reboot /home/noob/iris-senses-watch.sh` line to `noob`'s
crontab while preserving existing entries, then start it once with `nohup`.
The wrapper uses `flock` to prevent duplicates and retries a failed collector
with a 10–300 second delay, pausing for 300 seconds after six failures in ten
minutes. Failure messages go to the system journal, with no separate growing
log file. The `nohup` start serves the current boot only; cron restarts it on
the next boot. The source system unit is retained for a future migration.
Install Nexus unit and timer with `sudo -n install`, reload systemd, and enable
the Nexus timer. No automatic reboot.

The crontab edit is additive and repeatable. Run on Neo as `noob` after
verifying the wrapper hash:

```sh
tmp=$(mktemp)
crontab -l > "$tmp"
if ! grep -Fxq '@reboot /home/noob/iris-senses-watch.sh' "$tmp"; then
    printf '%s\n' '@reboot /home/noob/iris-senses-watch.sh' >> "$tmp"
    crontab "$tmp"
fi
rm -f "$tmp"
```

## Verify and expected output

- `pgrep -af iris-senses-relay.py` on Neo shows one collector and
  `systemctl is-active iris-senses-sync.timer` on Nexus returns `active`.
- Neo `python3 /home/noob/iris-senses-relay.py status` returns JSON with
  increasing `total` and a nonnegative `pending` count.
- Nexus `python3 /noobia/iris/senses/relay.py sync` returns `{"received":N}`.
  A second pull returns zero until new events arrive.
- `irisctl-usb ping` still succeeds while the collector is active; Neo records
  link transitions and reconnects. VM status remains its preflight state.
- Temporarily stop the Nexus timer, generate a harmless ESP event, verify the
  Neo `pending` count grows, then resume the timer and verify the same ID on
  Nexus exactly once. Keep this bounded; do not unplug hardware for this test.

## Disable and rollback

Disable with `sudo -n systemctl disable --now iris-senses-sync.timer` on Nexus.
On Neo remove only the Iris `@reboot` crontab line, then stop the wrapper and
its child collector. This
immediately stops collection and delivery without disturbing Iris's VM or
other Neo services. Keep both SQLite databases as recovery evidence. If the
service interferes with commands, disable Neo first. Remove only the files
listed in this packet after saving database copies; reload systemd. Restoring
the previous state requires no firmware change.

Attendance: Aria at both installations; Noob nearby for visible Iris checks
and the local power/USB override. No physical cable action is part of install.
