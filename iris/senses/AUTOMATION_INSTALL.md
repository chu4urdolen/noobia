# Iris Neo automation install packet

Scope: install a root-free, single-instance local automation loop on Neo.
The install begins with **no rules** and cannot change ESP firmware or VM.
Noob waived a second reviewer for this task; Dushich reviews code and this
packet. Installer: Aria.

| Payload | Neo path | Mode | SHA-256 |
| --- | --- | --- | --- |
| `automation.py` | `/home/noob/iris-automation.py` | 0644 | `93c5e6a23723350abacfb481710c3645e03156930e0fcbbc1c461155993f9a75` |
| `automation-watch.sh` | `/home/noob/iris-automation-watch.sh` | 0755 | `c73b4fd45642856bbf1edd7836aace24b02c960f8f8c4d064f0b7dc86f8d8b5c` |
| `automation-scripts/link-note.py` | `/home/noob/iris-automation-scripts/link-note.py` | 0644 | `f4f30a2c3c4b2e1625484bdcdc78c33617df3dfff11bddc07f6972d2ad63b40f` |

State: existing `/home/noob/iris-senses.sqlite3`; new tables
`automation_rules` and `automation_runs`. Keep the file and its WAL files on
rollback. The `iris-automation-disable` file is the local stop switch.

## Preflight

Verify hashes and `python3 -m unittest discover -s iris/senses -p
'test_automation.py' -q`; confirm Neo SSH, existing relay, and free disk.
Confirm no existing `iris-automation` cron entry, process, script or stop file.
Record the crontab before editing. Confirm Dushich PASS.

## Install and verify

Copy only the three named payloads over pinned Neo SSH to temporary names,
verify hashes there, then atomically rename and set the listed modes. Create
the script directory mode 0700. Add exactly one `@reboot
/home/noob/iris-automation-watch.sh` crontab entry, preserving every old line.
Start one detached wrapper for this boot. Verify one loop process and an empty
rule list. Add the harmless example rule `neo\\.usb LINK_DOWN` → `link-note`
only after the loop is healthy; check one captured LINK_DOWN creates one
`automation_runs` row and one `neo.automation` feedback event. Replay must
create no second run. The example only prints a local result.

## Disable and rollback

`touch /home/noob/iris-automation-disable` stops new actions. Remove only the
named cron line, terminate only the wrapper and automation loop, and restore
prior files if any. Keep the SQLite state for recovery. Remove the stop file
only when an operator intends to resume automation.

Attendance: Aria for installation; no Neo reboot or ESP change.
