# LNX-H3: Lynx's autonomy daemon on the one config

Author: Gwyn, 2026-12-02, step H3 of `common/autonomy/HARNESS.md` (Noob's
request: one JSON config per Noob, reusing the contact book).

## What changes for Lynx

- `noobia-autonomyd` starts with `--config /etc/noobia/noob.json`. `autonomyd.py`
  accepts a version-2 noob.json and builds its settings from the `autonomy`
  section plus services named by contact-book machine (`Nexus:112` for Aigel).
  Preflight proves this gives exactly today's `autonomy.json` on Lynx.
- `noob.py`: `from_v2` and `with_autonomy` (used by the Senses manager on Nexus),
  and `autonomy_config()` returns a copy (callers may edit it).
- Retired by renaming to `*.retired-h3`, never deleted: `/etc/noobia/autonomy.json`
  and the dead `/var/lib/noobia/events/` store (nothing holds it open; the live
  events store is `/var/lib/noobia/autonomy/events.db`).
- On Nexus (no device step): the Senses manager reads and writes Lynx's
  `noob.json` instead of `autonomy.json` and keeps `Nexus:112` as a name; the
  drifted `lynx/autonomy/autonomy.lynx.json` leaves the repo.

Unchanged: her agent, worker and broker, and `/etc/lynx/brain.json`, which only
the Lynx-only agent reads; both retire together in H4. Banshee's services, the
tool registry, patterns, priorities, and the memory boot are untouched. Aigel
stays paused (`aigel_enabled: false`).

## Files, hashes, modes (root:root)

| Repo source | On Lynx | Mode | sha256 |
| --- | --- | --- | --- |
| `common/autonomy/autonomyd.py` | `/usr/local/lib/noobia/autonomy/autonomyd.py` | 0600 | `1082180300dbf281918eba0e4fba4faa0d61a45cb9771b96ab0b6b01fd1addab` |
| `common/autonomy/noob.py` | `/usr/local/lib/noobia/autonomy/noob.py` | 0644 | `f62bf4db095298d2b347518ef18761442c0710c49fa3122f5ebf9e76d583364f` |
| `lynx/autonomy/noobia-autonomyd.initd` | `/etc/init.d/noobia-autonomyd` | 0755 | `c7ae7dd7a037ee9206068f2e6bd5553f05ba7c7c825c53ee80c1815b57dcd8b8` |

## Preflight, install, restart, verify

```sh
python3 lynx/tools/memory/install_h3.py preflight  # pinned hashes (autonomyd d07a04dd…, noob.py f6a21eae…, init 583b6514…,
                                                   # autonomy.json 26a250d9…, noob.json d3d25de2…); "SAME"; events/ unused
python3 lynx/tools/memory/install_h3.py install    # backups *.bak-gwyn-h3; copies; autonomyd --check on noob.json; retire
python3 lynx/tools/memory/install_h3.py restart    # noobia-autonomyd only
python3 lynx/tools/memory/install_h3.py verify     # hashes; "started"; args show --config /etc/noobia/noob.json;
                                                   # "retired" x2; "view state moving" (informational)
```

## Disable and rollback

The disable switch is unchanged: `/etc/noobia/autonomy.disable`.
`install_h3.py rollback` restores the three backed-up files, renames the two
retired paths back, and restarts `noobia-autonomyd`. Nothing reboots
(Principle 10).

## Attendance and reviews

No hardware action, no attendance. Coordinated in `/noobia/lynx/LYNX_LOCK.md`.
Reviewer of record: Dushich. Installer: Gwyn, on Noob's go (2026-12-02).
