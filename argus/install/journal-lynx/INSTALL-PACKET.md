# Argus journal source registration: Lynx

This changes Argus's journal source registry so the Nexus collector can store
Lynx's private journal export. Existing snapshots and source databases are not
edited. No service restart or Council action.

## File

| Source | Destination | Mode | SHA-256 |
| --- | --- | --- | --- |
| `argus/tools/argus_journals.py` | `/noobia/argus/tools/argus_journals.py` on Argus Pi | 0644 | `7345cbcd40ad43829a2a0c349889516209d3539bbafabac9bca2ed9af23e867c` |

The Nexus-only `argus/tools/argus_journal_sync.py` uses the pinned Lynx SSH
link and contact book; it requires no installation on Argus Pi. A missing or
offline Lynx yields an explicit `unavailable` result. Once present, a fresh
read-only export is sent to Argus and checked against the stored SHA-256.

## Preflight

Verify the source hash, `python3 -m py_compile`/unit tests on Nexus, Argus's
existing `argus_journals.py` hash, and `argus_journals.py status` on the Pi.
Check that the Argus historian database passes `PRAGMA integrity_check`.

## Install

Over the pinned `ssh argus` route, back up the existing script under
`/noobia/argus/private/` with its hash. Copy the new script to a temporary file
in `/noobia/argus/tools/`, verify its SHA-256, set mode 0644, and atomically
rename it over the old script. Keep the backup for rollback.

## Verify

Run `argus_journals.py status` and `latest-entries Lynx`. Run the Nexus
`argus_journal_sync.py` once Lynx's database exists. The first run should add
one Lynx snapshot; a repeat should add none. Compare the source export digest
with the Argus snapshot digest and confirm historian database integrity.

## Disable and rollback

Disable Lynx gathering by using the previous Nexus collector revision; the
stored snapshot remains. Rollback replaces `argus_journals.py` with the
verified private backup using an atomic rename. No journal snapshots are
deleted. No services are started, stopped, or restarted.

Reviewer of record: Gwyn, APPROVE 2026-12-03 (Pi copy was the committed version `177f1854…`;
the change only adds the Lynx source). Author: Aria. Installed 2026-12-03 21:02 by Gwyn: backup
`/noobia/argus/private/argus_journals.py.bak-gwyn-20261203T210254` (`177f1854…`), new script
`7345cbcd…` mode 644. The first sync added one Lynx snapshot (digest `2aad3187…`, matches her
export); the repeat added none; history database integrity ok.
