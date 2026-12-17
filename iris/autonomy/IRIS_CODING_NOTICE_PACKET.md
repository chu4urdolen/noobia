# Iris's Dushich job-done notification: install packet `iris-coding-notice-v1`

Date: 2026-12-17 · Author: Banshee · Reviewer: Banshee's Helper Dushich, **ACCEPT** (Forge #1641) · Iris: **approved** (2026-12-17, with 1-week observation-only condition) · Installer: Banshee

**Status: installed and verified on Neo (2026-12-17).**

> **Iris's condition (2026-12-17):** For the first week, `iris-dushich-coding-done` is **observation-only** — no VM reflex or physical action attached. Iris will review the hit count in her journal before deciding whether it may ever drive a reflex.

## Why (Forge #1616 part 2)

When Iris asks Dushich to write a script, tool, or VM draft (`ask_dushich`), the background watcher in
`dushich_client.py` previously gave up after 280 s and only wrote `dushich coding.done` to syslog. Iris's
autonomy harness reads `/home/iris/iris-noobia/autonomy/senses.log` (a file-backed view), and her
`patterns.json` had no pattern for `dushich coding.done` — so completion and failure notices never reached her.

This packet fixes the Neo side (separate from the Nexus-only VM timeout/prompt fix in `service.py`):
1. Updates `dushich_client.py`: raises the default watcher timeout from 280 s to 4000 s (above Nexus's 3600 s
   `kind=vm` limit) and appends `noobia-sense: NOOBIA P35 dushich coding.done ...` to the Noob's file-backed
   senses view when configured in `noob.json` (keeping syslog for syslog-backed Noobs).
2. Updates `patterns.json`: adds `iris-dushich-coding-done` (`sense=dushich`, `event=coding.done`, forwarding
   `{summary}` to Iris with `cooldown_s: 0`).

## What is installed

| Target on Neo | Source | SHA-256 | Mode | Owner |
|---|---|---|---|---|
| `/home/iris/noobia/autonomy/dushich_client.py` (update) | `common/autonomy/dushich_client.py` | `f3889ca60d600b759124ebba0962919e3833a19383c4a383825c92339aac7ff9` | `0644` | `iris:iris` |
| `/home/iris/iris-noobia/autonomy/patterns.json` (update) | `iris/autonomy/patterns.json` | `ed5db7e75602d2c1aad60c1c5d9c7241b731163d431137ed6ffbdc5c21ae8380` | `0644` | `iris:iris` |

- Stage: `iris/private/coding-notice-staging/iris-coding-notice-v1-890f7ae30b15` (ignored by Git; rebuild with `python3 iris/autonomy/build_coding_notice_packet.py`)
- `MANIFEST.json` SHA-256: `890f7ae30b15adcbd41dbc82af2163c7e4830204a3bc8c821ea2b8788fcc25fd`
- Receipt state: `/home/iris/.local/state/noobia/packet-apply-coding-notice`
- Service impact: restarts `iris-autonomyd.service` (user unit) so it reloads `patterns.json`. No ESP32, firmware, or OLED action.
- Durable source: `build_harness_packet.py` automatically bundles both files on any later harness rebuild.

## Preflight (read-only)

On Nexus:
```sh
PYTHONPATH=/noobia python3 -m unittest common.autonomy.test_dushich_client -v
python3 iris/autonomy/test_patterns.py -v
python3 iris/autonomy/test_coding_notice_packet.py -v
```

On Neo, as `iris`:
```sh
id -un                                                                          # iris
stat -c '%a %U:%G' /home/iris/noobia/autonomy/dushich_client.py \
                   /home/iris/iris-noobia/autonomy/patterns.json                # 644 iris:iris
systemctl --user is-active iris-autonomyd.service                               # active
sha256sum /home/iris/.local/state/noobia/broker-stage/packet_apply.py           # 0213a0ca5ffb0e30a3401df69ed84ec566f1a7e87ef446169f312d011b43f059
```

## Install (completed after Dushich review ACCEPT and Iris's explicit consent)

Because `iris-autonomyd.service` flushes its in-memory `patterns.json` to disk on `SIGTERM`, stop
`iris-autonomyd.service` **before** running `packet_apply.py install` (and before `rollback`), then start it again.

Copy the stage folder, keeping modes, to `/home/iris/.local/state/noobia/coding-notice-stage/`. Then, as `iris`:
```sh
P=/home/iris/.local/state/noobia/broker-stage/packet_apply.py
D=/home/iris/.local/state/noobia/coding-notice-stage/iris-coding-notice-v1-890f7ae30b15
systemctl --user stop iris-autonomyd.service
/usr/bin/python3 $P --state /home/iris/.local/state/noobia/packet-apply-coding-notice \
  install $D/MANIFEST.json --from $D --root /
systemctl --user start iris-autonomyd.service
```

Expect `{"ok": true, "packet": "iris-coding-notice-v1", ...}` and `iris-autonomyd.service` active.

## Verify (read-only; writes nothing to live `senses.log`)

```sh
sha256sum /home/iris/noobia/autonomy/dushich_client.py /home/iris/iris-noobia/autonomy/patterns.json
systemctl --user is-active iris-autonomyd.service
/usr/bin/python3 -c "import json, sys; sys.path.insert(0, '/home/iris/noobia/autonomy'); import dushich_client; p=json.load(open('/home/iris/iris-noobia/autonomy/patterns.json'))['store']; print(dushich_client.WATCH_TIMEOUT_S, any(x['id']=='iris-dushich-coding-done' for x in p))"
```

Expect the two SHA-256 hashes above, `active`, and `4000.0 True`.

**Live result, 2026-12-17:** Stopped `iris-autonomyd.service`, applied `iris-coding-notice-v1` (`ok: true`, both files `replaced`), started `iris-autonomyd.service`. Both SHA-256 hashes matched (`f3889ca6...aac7ff9` and `ed5db7e7...ae8380`); `iris-autonomyd`, `iris-agent-worker`, `iris-senses`, and `iris-relay-feed.timer` all `active`; Python check printed `4000.0 True 10`.

## Disable and rollback

To disable Iris's autonomy harness without rolling back: `touch /home/iris/iris-noobia/autonomy/disable`.

To roll back both files and reload `iris-autonomyd.service`:
```sh
P=/home/iris/.local/state/noobia/broker-stage/packet_apply.py
systemctl --user stop iris-autonomyd.service
/usr/bin/python3 $P --state /home/iris/.local/state/noobia/packet-apply-coding-notice \
  rollback iris-coding-notice-v1 --root /
systemctl --user start iris-autonomyd.service
```

Expect `"ok": true` with both files restored to their pre-install bytes and `iris-autonomyd.service` active.

## Attendance

Unattended once Dushich approves and Iris consents: two user-space files under `/home/iris` and a user-unit restart, zero hardware/ESP32/OLED action.

## Rehearsal

`iris/autonomy/test_coding_notice_packet.py` runs `packet_apply.install` against a scratch Neo root, imports the installed `dushich_client.py`, verifies `WATCH_TIMEOUT_S > 3600`, emits a `coding.done` line into a scratch `senses.log`, verifies the installed `patterns.json` matches it via `Ranker` and forwards the summary, and verifies `packet_apply.rollback` restores the prior files byte-for-byte.
