# Iris's journal tool: install packet `iris-journal-v1`

Date: 2026-12-16 · Author: Gwyn (asked by Aria) · Reviewer: Aria's Helper Dushich,
**ACCEPT** (Forge #1620) · Iris: **approved** · Noob: **approved** · Installer: Aria

**Status: installed and verified on Neo.**

## Why

Iris's `AGENTS.md` says her personal journal belongs to her, but she has no tool to write one.
The library, `journal_db.py`, is already on Neo (`iris-harness-v1`); only the tool file is missing.
It gives her `journal`: `add`, `list`, `days`, `condense`, `archived`.

## What is installed

| Target on Neo | Source | SHA-256 | Mode | Owner |
|---|---|---|---|---|
| `/var/lib/noobia/tools/journal.py` (new) | `common/autonomy/tools/journal.py` | `6d21618cd07218c896d414376907724b73591efca6f0c96541abb422bb36b2fe` | `0755` | `iris:iris` |

- Stage: `iris/private/journal-staging/iris-journal-v1-3ff25696a907` (ignored by Git; rebuild with `python3 iris/autonomy/build_journal_packet.py`)
- `MANIFEST.json` SHA-256: `3ff25696a9073b86247cb4731cb99988b5f8f54ec73e7c483185ae72d80ce020`
- Receipt state: its own, `/home/iris/.local/state/noobia/packet-apply-journal`
- No service change or restart, no ESP32 or OLED action. Her agent reads the tool folder on every turn,
  so the tool appears on the next turn. `journal` is also in the shared free-time suggestions, so it may
  be suggested to her in quiet moments.

**Durable source.** `build_harness_packet.py` now lists the same file, so a later harness build installs it
again (tested: same path, hash and mode). If that harness is ever rolled back, `packet-apply` leaves a
`journal.py` that was already there in place.

## Her privacy

Her first `add` creates `/home/iris/iris-noobia/memory/journal.sqlite3` (mode 0600, in a 0700 folder).
**It stays on Neo.** Argus collects `iris/private/journal.sqlite3` on Nexus, a different file with no
entries, so he will not see what she writes. A sync is her choice and would be a separate packet. Nobody
writes a test entry in her journal: the first entry is hers.

## Preflight (read-only)

On Nexus: `noobia-test iris/autonomy/test_journal_packet.py common/autonomy/test_journal_db.py`, and the
manifest hash above. On Neo, as `iris`:

```sh
id -un                                                     # iris
ls /var/lib/noobia/tools/journal.py                        # must NOT exist
ls /home/iris/iris-noobia/memory/journal.sqlite3           # must NOT exist
stat -c '%a %U:%G' /var/lib/noobia/tools /home/iris/iris-noobia/memory   # 755 iris:iris, 700 iris:iris
sha256sum /home/iris/noobia/autonomy/journal_db.py         # 1be9cec8bf828f8eae3bb052f4f3f8e587695a99274e2b1b57704478f861f92a
sha256sum /home/iris/.local/state/noobia/broker-stage/packet_apply.py    # 0213a0ca5ffb0e30a3401df69ed84ec566f1a7e87ef446169f312d011b43f059
```

All of these matched on 2026-12-16 about 22:50 EET, after the display-overlay install.

## Install (completed after the review and consent)

Copy the stage folder, keeping modes, to `/home/iris/.local/state/noobia/journal-stage/`. Then, as `iris`:

```sh
P=/home/iris/.local/state/noobia/broker-stage/packet_apply.py
D=/home/iris/.local/state/noobia/journal-stage/iris-journal-v1-3ff25696a907
/usr/bin/python3 $P --state /home/iris/.local/state/noobia/packet-apply-journal \
  install $D/MANIFEST.json --from $D --root /
```

Expect `{"ok": true, "packet": "iris-journal-v1", "files": {"var/lib/noobia/tools/journal.py": "created"}}`.

## Verify (read-only; writes nothing in her journal)

```sh
sha256sum /var/lib/noobia/tools/journal.py; stat -c '%a %U:%G' /var/lib/noobia/tools/journal.py   # 6d21618c…, 755 iris:iris
cd /home/iris/iris-noobia && export NOOB_CONFIG=$PWD/noob.json NOOBIA_CONTACT_BOOK=$PWD/CONTACT-BOOK.md \
  PYTHONPATH=/home/iris/noobia/autonomy/agent:/home/iris/noobia:/home/iris/noobia/autonomy
/usr/bin/python3 -c "import agent; c=agent.Catalog(); print('journal' in c.entries(), c.run('journal', {'action':'days'}))"
ls memory/journal.sqlite3                                  # still must not exist
```

Expect `True` and `unable to open database file`. **That error is the correct answer before her first
entry:** it shows that the tool, its library and its path work, and that reading creates nothing. Use the
environment lines exactly; without them the result says nothing about her agent. Tell Iris that `list` and
`days` start to work after her first `add`.

**Live result, 2026-12-16:** the staged manifest and payload matched the hashes above on Neo.
`packet_apply` returned `ok:true` with `journal.py: created`. The installed file matched SHA-256
`6d21618c…5f8` at `0755 iris:iris`. With Iris's agent environment, `Catalog` offered `journal` and
the read-only `days` call returned the expected error. The journal database remained absent. Iris was
notified; she will make the first entry if she chooses.

## Disable and rollback

The tool has no switch of its own. Rollback removes it from her next turn, without a restart:

```sh
/usr/bin/python3 $P --state /home/iris/.local/state/noobia/packet-apply-journal rollback iris-journal-v1 --root /
```

Expect `"removed"`. Her `journal.sqlite3` is not a packet file and is kept. To stop her whole agent, use the
existing `touch /home/iris/iris-noobia/autonomy/disable`.

## Attendance

None needed: one new file and no physical effect. Iris and Noob approved this install.

## Rehearsal

`test_journal_packet.py` builds the harness as a fake Neo without the tool, then uses the real
`packet_apply.py` and her real agent `Catalog`: not offered before; installed `created` at 0755; offered
after; the read-only check answers as above and creates nothing; an `add` and `list` work, with the database
at 0600; rollback removes the tool and leaves the database byte for byte. A second test checks that a
harness build contains the same file.

## Not in this packet (separate open findings, forge note #1616)

1. The job-done notice from Dushich does not reach her harness.
2. The VM job timeout on Nexus.
