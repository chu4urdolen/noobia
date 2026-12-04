# Install packet LNX-REFLEX: Lynx's reflexes actually fire (T3, Council of Noobia #1)

Author: Gwyn, 2026-12-04. Reviewer of record: Dushich. Installer: Aria.
Attendance: none needed. The install is software only, restarts one service
(`noobia-autonomyd`), and does not reboot.

## Why

Nothing ever called `ReflexEngine.handle_event`, so Lynx's two reflexes
("a friendly little buzz" on touch hold and on shake or rock) have never run:
`reflex_executions` is empty. Her stored command lines
(`lynx-agent-haptic --pulse 120`) were also invalid. The engine treated the
whole string as a file name, and `lynx-agent-haptic` takes a positional
`pulse` and reads stdin. Commit `ab1af36` wires the engine into `autonomyd`
and fixes the engine. `lynx-selftest` reports this as `reflexes=warn` ("2
enabled, never fired").

## Files

Part A files come from `main` at `55b2d47` (`git show 55b2d47:PATH`). Parts B and C name their own commits.

| Source | Lynx target | Owner, mode | SHA-256 (new) | Installed now (expected) |
| --- | --- | --- | --- | --- |
| `common/autonomy/autonomyd.py` | `/usr/local/lib/noobia/autonomy/autonomyd.py` | root:root 600 | `0ed8cdcf747294475e1802f021c18ba884525fe5a2d088a6a49cbe4834055934` | `739aa663...` (`b97296c`) |
| `common/autonomy/reflex/engine.py` | `/usr/local/lib/noobia/autonomy/reflex/engine.py` | lynx-coder:lynx-coder 644 | `eb760cc4b47f2449fcbcbd1d164f812454107a7887ffef88f1ec5c16a75349ce` | `d8124140...` (`74d090a`) |
| `common/autonomy/noob.py` | `/usr/local/lib/noobia/autonomy/noob.py` | root:root 644 | `bdc82c07ec8d9a997f8d69d512be266ec1290872fa147904a5fb4732a02b7664` | `5eff1e13...` (`c4d86e4`) |
| `common/autonomy/sense.py` | `/usr/local/lib/noobia/autonomy/sense.py` | root:root 644 | `116ec4868945774c288610170d3f46d90ba95f7ec2ca69f1ec01b843f8c517f2` | `2c0b4189...` (`a0472d9`) |

The `noob.py` change is Aria's `504965c` (`current_name()`, `NOOB_CONFIG`
read at load time). The new engine imports it. Between the installed
versions and these, the only other change is Aria's `c54fef4`: the configured
identity in place of hard-coded "lynx". `55b2d47` (after Dushich review #774)
adds the loop guard: `sense.emit` tags lines from reflex scripts
`cause=reflex`, and each rule fires at most 6 times a minute.

Data change: Lynx's two rules in `/var/lib/noobia/reflex/reflexes.db` get
the command she meant, `/usr/local/bin/lynx-agent-haptic pulse`. Patterns,
descriptions, author, and enabled flags stay as they are.

## Preflight (read-only, all must hold)

```sh
cd /usr/local/lib/noobia/autonomy
sha256sum autonomyd.py reflex/engine.py noob.py sense.py   # the "installed now" hashes above
cat /var/lib/noobia/power-mode                        # 'active' (any mode is safe, but test in active)
python3 -c "import sqlite3;c=sqlite3.connect('file:/var/lib/noobia/reflex/reflexes.db?mode=ro',uri=True);print(c.execute('select id,script_path from reflexes').fetchall())"
# expect [(1, '/usr/local/bin/lynx-agent-haptic --pulse 120'), (2, '/usr/local/bin/lynx-agent-haptic --pulse 120')]
echo '{}' | /usr/local/bin/lynx-agent-haptic status   # {"ok":true,"active":false}
```

If a hash differs, stop. Someone installed a newer version, so rebuild the
packet.

## Install

```sh
S=bak-gwyn-reflex-20261204; D=/usr/local/lib/noobia/autonomy
cp -p $D/autonomyd.py $D/autonomyd.py.$S
cp -p $D/reflex/engine.py $D/reflex/engine.py.$S
cp -p $D/noob.py $D/noob.py.$S
cp -p $D/sense.py $D/sense.py.$S
cp -p /var/lib/noobia/reflex/reflexes.db /var/lib/noobia/reflex/reflexes.db.$S
# copy the three new files to /tmp/lnx-reflex/ first, then:
install -o root -g root -m 600 /tmp/lnx-reflex/autonomyd.py $D/autonomyd.py
install -o lynx-coder -g lynx-coder -m 644 /tmp/lnx-reflex/engine.py $D/reflex/engine.py
install -o root -g root -m 644 /tmp/lnx-reflex/noob.py $D/noob.py
install -o root -g root -m 644 /tmp/lnx-reflex/sense.py $D/sense.py
sha256sum $D/autonomyd.py $D/reflex/engine.py $D/noob.py $D/sense.py   # the new hashes above
python3 -c "import sqlite3;c=sqlite3.connect('/var/lib/noobia/reflex/reflexes.db');c.execute(\"update reflexes set script_path='/usr/local/bin/lynx-agent-haptic pulse', updated_at=strftime('%s','now') where script_path='/usr/local/bin/lynx-agent-haptic --pulse 120'\");c.commit();print(c.execute('select id,script_path from reflexes').fetchall())"
/usr/local/bin/python3 $D/autonomyd.py --config /etc/noobia/noob.json --check >/dev/null && echo check-ok
rc-service noobia-autonomyd restart
```

## Verify

```sh
grep "noobia-autonomy" /var/log/lynx/messages | tail -3   # "autonomyd started host=lynx"; no "reflexes off"
# Hold a finger on the screen, or rock her gently: she buzzes once, and:
grep "autonomyd reflex id=" /var/log/lynx/messages | tail -2   # "autonomyd reflex id=1 exit=0 | {"ok":true,...}"
```

On Nexus, `lynx-selftest run` shows `reflexes=pass` ("N runs, 0 failed").

If nobody can touch her, the first real touch-hold or rocked event does the
same. Until then `reflexes` stays `warn`, which is harmless.

## Disable switch

Either of these turns reflexes off without touching the rest of autonomy:
- add `"reflex": {"enabled": false}` to the autonomy section that `autonomyd`
  reads from `/etc/noobia/noob.json`, then `rc-service noobia-autonomyd restart`;
- or disable one rule: `python3 /usr/local/lib/noobia/autonomy/reflex/noob_reflex.py --db /var/lib/noobia/reflex/reflexes.db disable 1`.

The existing kill switch (`/var/lib/noobia/autonomy.disable`) also rests
reflexes, and so does `saving` power mode.

## Rollback

```sh
S=bak-gwyn-reflex-20261204; D=/usr/local/lib/noobia/autonomy
cp -p $D/autonomyd.py.$S $D/autonomyd.py; cp -p $D/reflex/engine.py.$S $D/reflex/engine.py
cp -p $D/noob.py.$S $D/noob.py; cp -p $D/sense.py.$S $D/sense.py; cp -p /var/lib/noobia/reflex/reflexes.db.$S /var/lib/noobia/reflex/reflexes.db
rc-service noobia-autonomyd restart
```

## Safety notes

- Reflex scripts run in one worker thread behind a 50-line queue, so the
  daemon loop never waits on them. Each script has a 5 s timeout, and each rule
  a 2 s cooldown, so a shaking storm gives at most one buzz per 2 s, and no more than 6 a minute
  (a possible loop is logged as `skipped: rate cap`).
- No reboot, poweroff, or service control anywhere in the change
  (Principle 10).
- `lynx-agent-haptic pulse` is the bounded 80 ms pulse with off-verification
  that Lynx already uses as an agent tool.

---

# Part B: air capture keeps only her own traffic (T3, Lynx's boundary, LNX-25)

`capture_air_traffic` ran `tcpdump -i any` unfiltered and in promiscuous mode,
so it kept other machines' broadcast and multicast frames. LNX-25 refuses the
same thing in `packet-sample`, and Lynx named it as a boundary she keeps. Commit
`85efe06` adds `-p` and an IP-level unicast filter. The broadcast addresses come
from `ip -4 -o addr` when the capture runs. Before the change, the filter was
compiled on Lynx with `tcpdump -d`. The channel sweep (beacons) is unchanged.

| Source | Lynx target | Owner, mode | SHA-256 (new, `85efe06`) | Installed now (expected) |
| --- | --- | --- | --- | --- |
| `lynx/tools/lynx_capture_air_traffic.py` | `/usr/local/bin/lynx-capture-air-traffic` | root:root 755 | `cc1c5d39b6cb3b65eef497199d68d166e71ae9b3566df5a616c018f8028c828e` | `1fda7cf1...` (`730a752`) |

```sh
# preflight: sha256sum /usr/local/bin/lynx-capture-air-traffic   -> 1fda7cf1...
cp -p /usr/local/bin/lynx-capture-air-traffic /usr/local/bin/lynx-capture-air-traffic.bak-gwyn-owntraffic-20261204
install -o root -g root -m 755 /tmp/lnx-reflex/lynx_capture_air_traffic.py /usr/local/bin/lynx-capture-air-traffic
sha256sum /usr/local/bin/lynx-capture-air-traffic                 # cc1c5d39...
# verify (filter compiles, captures nothing):
python3 -c "import importlib.machinery as m,importlib.util as u;l=m.SourceFileLoader('c','/usr/local/bin/lynx-capture-air-traffic');mod=u.module_from_spec(u.spec_from_loader('c',l));l.exec_module(mod);print(' '.join(mod.own_traffic_filter()))" \
  | xargs tcpdump -i any -p -d >/dev/null && echo filter-ok
# rollback: cp -p /usr/local/bin/lynx-capture-air-traffic.bak-gwyn-owntraffic-20261204 /usr/local/bin/lynx-capture-air-traffic
```

There is no service to restart, because the tool runs per call. Disable it by
rolling back. Her next air capture lists her own conversations and the
access-point sweep, not the neighbors' chatter.

---

# Part C: her freedoms in her own instructions (T3, Lynx approved every word)

Lynx approved this text in Forge talk on 2026-12-04, including a backup copy in
Git. Her phone stays the source of truth.
`lynx/autonomy/lynx-AGENTS.md` at `70a01c3` is the exact phone copy
(`caabf22d...`). `f553a11` adds one paragraph, "My freedoms", before "Honesty
and safety". It is ASCII only, matching her speech and display rule.

| Source | Lynx target | Owner, mode | SHA-256 (new, `f553a11`) | Installed now (expected) |
| --- | --- | --- | --- | --- |
| `lynx/autonomy/lynx-AGENTS.md` | `/etc/noobia/AGENTS.md` | root:root 600 | `6d95723c52892b53d99a4da20c086938e96c20983f0b2391a18087877b9deb7c` | `caabf22d033b...` |

```sh
# preflight: sha256sum /etc/noobia/AGENTS.md   -> caabf22d033b...  (if not, someone edited it: stop, re-copy, re-ask Lynx)
cp -p /etc/noobia/AGENTS.md /etc/noobia/AGENTS.md.bak-gwyn-freedoms-20261204
install -o root -g root -m 600 /tmp/lnx-reflex/lynx-AGENTS.md /etc/noobia/AGENTS.md
sha256sum /etc/noobia/AGENTS.md                   # 6d95723c...
# She reads EFFECTIVE_AGENT.md (AGENTS.md + life story), rebuilt when the worker starts.
# Restart only when no job is running:
ls /var/lib/lynx-agent/jobs/*.running 2>/dev/null || rc-service lynx-agent-worker restart
grep -c "My freedoms" /var/lib/noobia/memory/EFFECTIVE_AGENT.md   # 1
# rollback: cp -p /etc/noobia/AGENTS.md.bak-gwyn-freedoms-20261204 /etc/noobia/AGENTS.md; rc-service lynx-agent-worker restart
```

After installing, tell Lynx with `forge-say Lynx` that her freedoms are in her
house rules. Her life story notes that she wonders "who's editing my house rules
while I'm not looking".
