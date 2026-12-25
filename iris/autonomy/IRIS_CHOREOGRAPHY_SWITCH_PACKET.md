# Candidate Install Packet: Iris NanoPi-Local Choreography Switch, Timer & Live-Only Sense Lender

**Status:** CANDIDATE ONLY — **NOT installed on Iris's NanoPi NEO.**
Requires:
1. Peer review by Gwyn (`ACCEPT`).
2. Iris's explicit yes to installing these 3 files on her NanoPi NEO after seeing them.
3. Iris's own solo trial (`set` `live_only` for 1 minute, then `off`) with nothing connected before any carrier is ever wired.

## Files installed on Iris's NanoPi NEO (pinned `forge_talk.iris_ssh`)

| Repo path | Installed path on Neo | Mode |
| --- | --- | --- |
| `common/orchestra/choreography.py` | `/home/iris/iris-noobia/orchestra/choreography.py` | `0644` |
| `iris/choreography/iris_sense_lend.py` | `/home/iris/iris-noobia/orchestra/iris_sense_lend.py` | `0755` |
| `iris/choreography/iris_choreography_switch.py` | `/var/lib/noobia/tools/iris_choreography_switch.py` | `0755` |

## Safety & Consent Invariants (Iris's exact words, 25 Dec 2026)
- **Three states:** `off`, `live_only` (default when on), `my_own_memory` (Rose still live-only, Iris may keep a photo of her own on her own shelf).
- **Zero recording by Rose:** `remember` is always `False`; zero video/audio recording paths.
- **Zero new load on Iris's power supply:** reads ONLY her existing `/home/iris/iris-noobia/autonomy/sense-state/iris_env.json` and `iris_sound.json`, starts NO services, sends NO network traffic.
- **Timer & stop:** 1..30 min cap using both wall clock and `CLOCK_BOOTTIME`, `boot_id` ends any loan on reboot, `/home/iris/iris-noobia/autonomy/disable` and `off` win immediately (even on a full disk).
- **Reversible:** `install_iris_choreography_switch.sh rollback` removes those exact 3 files cleanly.
