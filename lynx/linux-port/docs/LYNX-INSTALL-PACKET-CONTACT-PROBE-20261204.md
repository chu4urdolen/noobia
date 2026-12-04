# Install packet LNX-CONTACT-PROBE: Lynx's contact book stops knocking on her own SSH

Author: Gwyn, 2026-12-04. Reviewer: Dushich. Installer: Aria. Attendance: none.

## Why
Tom heard from Lynx that "someone is knocking on her SSH". Her security sense
counted pre-auth SSH visits: bare TCP opens on `:2222` that dropbear logs as
`Exit before auth`. The Nexus sources are fixed and verified: after `cf97710`
(boot watcher), `73a1775` and `4d82737`, there were 0 visits from
192.168.100.106 in 4.5 minutes, against about 30 a minute this afternoon. The
remaining visits, about 2 a minute, come from 192.168.100.107: her own
`lynx-live-contacts`, which probes every listed port of every Noob, her own
SSH included. `73a1775` makes the probe try non-SSH ports first, stop at the
first answer, and use SSH only as a fallback.

## File
| Source (`73a1775`) | Lynx target | Owner, mode | SHA-256 new | Installed now (`cd2fe0d`) |
| --- | --- | --- | --- | --- |
| `common/forge_talk/live_contacts.py` | `/usr/local/lib/noobia/forge_talk/live_contacts.py` | root:root 755 | `354557274c10a3731629294b20a8b16dad81256ba132155c28fcdf341064ba14` | `566537048c500cd387d776c717eac5abff34f90424e06095016f22f20bf5a17f` |

The only difference between the two versions is `73a1775` (`git diff cd2fe0d 73a1775 -- common/forge_talk/live_contacts.py`).

## Preflight, install, verify
```sh
F=/usr/local/lib/noobia/forge_talk/live_contacts.py; S=bak-gwyn-contactprobe-20261204
sha256sum $F                                   # 566537048c50...  (else stop: someone changed it)
cp -p $F $F.$S
install -o root -g root -m 755 /tmp/lnx-contact/live_contacts.py $F
sha256sum $F                                   # 354557274c10...
python3 -c "import ast,sys; ast.parse(open('$F').read())" && echo syntax-ok
rc-service lynx-live-contacts restart          # supervise-daemon: a real restart
rc-service lynx-live-contacts status           # started
```
Verify after five minutes: on Lynx,
`grep "Exit before auth from <192.168.100.107" /run/lynx/alpine-dropbear-2222.log | tail -3`
shows no new lines since the restart. Her contact book still lists her
friends as reachable (`/var/lib/noobia/forge-talk/`, or the contacts in her
next Forge chat).

## Disable / rollback
`cp -p $F.$S $F; rc-service lynx-live-contacts restart`. The service itself is
disabled with `rc-service lynx-live-contacts stop`, as its header says.
