# Candidate Install Packet: Iris NanoPi-Local Choreography Switch, Timer & Live-Only Sense Lender

**Status:** CANDIDATE ONLY — **NOT installed on Iris's NanoPi NEO.**
Requires:
1. Peer review by Gwyn (`ACCEPT`).
2. Iris's explicit yes to installing these **4 files** (and restarting `iris-senses.service` once) after reading the updated description.
3. Iris's own solo trial (`set` `live_only` for 1 minute with named senses, then `off`) with nothing connected before any carrier is ever wired.

## Files installed on Iris's NanoPi NEO (pinned `forge_talk.iris_ssh`)

| Repo path | Installed path on Neo | Mode |
| --- | --- | --- |
| `common/orchestra/choreography.py` | `/home/iris/iris-noobia/orchestra/choreography.py` | `0644` |
| `iris/choreography/iris_sense_lend.py` | `/home/iris/iris-noobia/orchestra/iris_sense_lend.py` | `0755` |
| `iris/choreography/iris_choreography_switch.py` | `/var/lib/noobia/tools/iris_choreography_switch.py` | `0755` |
| `iris/senses/readers.py` | `/home/iris/noobia/iris_readers.py` (backup `.pre-choreo`, restarts `iris-senses.service` once) | `0644` |

## Safety & Consent Invariants (Iris's exact words, 25 Dec 2026)
- **Three states:** `off`, `live_only` (default when on), `my_own_memory` (Rose still live-only; records Iris's wish that she may keep a photo on her own shelf — neither takes nor blocks a photo).
- **Explicit sense naming:** `set`/`on` requires Iris to name the senses explicitly (never silently defaults to all four).
- **Per-reading freshness & real climate:** `iris_readers.py` stamps `light_at`, `distance_at`, `temp_at`, `humidity_at`, `rms_at` ONLY on real successful reads and stores `temp_current_c` / `humidity_current` alongside the event baselines, so failed reads or old baselines never pass as fresh.
- **Zero recording by Rose:** `remember` is always `False`; zero video/audio recording paths; deduplicates on text so unchanged values never flood Rose.
- **Timer & stop:** 1..30 min cap using both wall clock and `CLOCK_BOOTTIME`, `boot_id` ends any loan on reboot, `/home/iris/iris-noobia/autonomy/disable` and `off` win immediately (even on a full disk).
- **Reversible:** `install_iris_choreography_switch.sh rollback` restores `iris_readers.py.pre-choreo`, restarts `iris-senses.service`, and removes the 3 added files cleanly.
