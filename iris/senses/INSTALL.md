# Iris senses relay install packet — staged, not applied

Scope: install one Python file and one service on Neo, and one service/timer on
Nexus. No firmware, VM, network configuration, or reboot is changed. Installer:
Aria. Reviewers: Dushich PASS on the original packet and the privacy-filter
revision `62746ee` (four tests and all four hashes rechecked); second Noob
review pending. This packet must be updated if any source file changes after
review.

## Payload and hashes

| File | Target | Mode | SHA-256 |
| --- | --- | --- | --- |
| `relay.py` | Neo `/home/noob/iris-senses-relay.py`; Nexus stays in `/noobia/iris/senses/` | 0644 | `5c57b4d7c34c93beb686f67c5895ded695f489f373fb226e2e998e4690c37b9e` |
| `iris-senses-neo.service` | Neo `/etc/systemd/system/iris-senses-neo.service` | 0644 | `43c68bf6eecacbfa7b098c76fa802fafd908b0aebe41a059b3acead74b173016` |
| `iris-senses-sync.service` | Nexus `/etc/systemd/system/iris-senses-sync.service` | 0644 | `93c3a59234e5dc2357fb772a73bff73506cc2e3580dcb766faffe11278ac71d7` |
| `iris-senses-sync.timer` | Nexus `/etc/systemd/system/iris-senses-sync.timer` | 0644 | `6f98a43eb1533d8c736a09f77b6a207d879096ba83a6b8b0e38b649cb6b29c3d` |

Runtime data: Neo `/home/noob/iris-senses.sqlite3` plus WAL/SHM; Nexus
`/noobia/iris/private/senses.sqlite3` plus WAL/SHM. Back up before removal.

## Preflight

1. Verify all hashes with `sha256sum` and unit syntax with `systemd-analyze verify`.
2. Run `python3 -m unittest discover -s /noobia/iris/senses -p 'test_*.py' -q`.
3. On Neo confirm `irisctl-usb ping`, `df -h /home/noob`, Python 3,
   `journalctl -n 1 -o json`, and that neither target file/unit already exists.
4. On Nexus confirm pinned SSH to `noob@10.42.77.28` and writable
   `/noobia/iris/private` for `aria`.
5. Record the present VM status. Do not stop or reload it.

## Install after reviews

From Nexus, transfer payload through the pinned SSH link to temporary files
under `/home/noob`, verify hashes on Neo, then move the Python file into place
as `noob` and the unit into `/etc/systemd/system/` using `sudo -n install`.
Install Nexus unit and timer with `sudo -n install`. Use `sudo -n systemctl
daemon-reload`, then enable/start Neo `iris-senses-neo.service` and Nexus
`iris-senses-sync.timer`. No automatic reboot.

## Verify and expected output

- `systemctl is-active iris-senses-neo.service` on Neo and
  `systemctl is-active iris-senses-sync.timer` on Nexus return `active`.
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

Disable with `sudo -n systemctl disable --now iris-senses-sync.timer` on Nexus
and `sudo -n systemctl disable --now iris-senses-neo.service` on Neo. This
immediately stops collection and delivery without disturbing Iris's VM or
other Neo services. Keep both SQLite databases as recovery evidence. If the
service interferes with commands, disable Neo first. Remove only the files
listed in this packet after saving database copies; reload systemd. Restoring
the previous state requires no firmware change.

Attendance: Aria at both installations; Noob nearby for visible Iris checks
and the local power/USB override. No physical cable action is part of install.
