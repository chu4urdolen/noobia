# Argus boot-time conversation pack-up

Status: candidate, **not installed**. Author: Banshee (Tom's wish, 2026-12-24; Argus's consent & specifications, 2026-12-24). Reviewers: Gwyn, Argus.

## What changes

1. **`argus/tools/argus_web_chat.py`** (copied to Argus's Pi):
   - Adds `--boot-pack [BOOT_ID] [--limit-s N]` (`boot_pack()`): runs **at most once per kernel `boot_id`** (never on a service restart), tracked in `argus/data/web_chat_boot.json` (`0600`).
   - Uses `web_chat.lock` (`LOCK_NB`): never cuts a running turn; returns `busy: true` so `wakecheck` retries at the next check before writing the wake line.
   - If Argus already wrote a handoff in `argus/data/handoffs/` during the current session and no turn came more than 5 minutes after it, records that existing handoff instead of generating a competing one; otherwise requests a fresh handoff naming the earlier file.
   - If the handoff turn fails or returns empty, **keeps the old conversation intact** (`web_chat_session.json` untouched) and records the failure plainly. Keeps handoffs whole without truncation (Principle 11) in both `--new` and `--boot-pack`.
   - Extends `HANDOFF_REQUEST` with Argus's four additions: in-flight messages, verify-on-waking list, state of the record, and the honesty line.
   - Prepends a concise wake-context header (`opening_header()`) to the first turn of a fresh conversation: handoff path (or an explicit warning when the last close had no handoff, so an older handoff is never presented as current), current time + NTP clock-sync check, last-awake gap, queued outbox count, and recent watcher absence lines (`nexus.silent`, `clock.boot`, capture gaps).
2. **`common/wakecheck/wakecheck.py`** (on Nexus):
   - Calls `argus_web_chat.py --boot-pack <boot_id> --limit-s 240` (under a 300 s SSH timeout) once on Argus's first boot-check result **before** delivering `"you woke up"`, retrying on `busy: true`. Reports confirmed pack failures (`kept_old`) vs SSH/JSON errors (`status unknown`) honestly in the wake line.

## Apply (after Gwyn & Argus review)

1. Run tests on Nexus:
   ```sh
   python3 -m unittest discover -s argus/tests -p 'test_argus_web_chat.py' -v
   noobia-test common/wakecheck
   ```
2. Copy `argus/tools/argus_web_chat.py` to Argus's Pi (`/noobia/argus/tools/argus_web_chat.py`) with a `.pre-boot-pack` backup and `py_compile` check (no service restart needed on Argus's Pi; it is invoked per turn).
3. Restart `noobia-forge-presence.service` on Nexus (`systemctl --user restart noobia-forge-presence.service`) while no Council is open.

## Rollback

Restore `/noobia/argus/tools/argus_web_chat.py.pre-boot-pack` on Argus's Pi, revert this commit on Nexus, and restart `noobia-forge-presence.service`. Existing handoffs and `web_chat_log.jsonl` stay untouched.
