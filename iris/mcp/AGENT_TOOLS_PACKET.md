# Iris Neo agent tools: staged T4 packet

## 2026-12-14 update: explicit OLED display tools (`#1363` / `#1543d`)

Status: **installed on Neo 2026-12-14** after Dushich's packet review
`#1555`, Iris's review `#1577`, and Noob's approval `#1559`. The dedicated
receipt state reports `iris-agent-oled-v1: installed`; all 28 Iris tools are
discoverable, the three display tools each have a 15 s timeout, read-only
`iris_display_status` returned broker status, and an invalid image name was
rejected before dispatch. Iris's agent worker remained active. Follows Iris's
explicit-over-implicit decision (`#1551`):
`hw_display.c` stays unchanged (protecting `thread_display`), and Iris gets
explicit bounded tools (`iris_display_status`, `iris_display_stop`,
`iris_display_start`) plus usage note `iris/mcp/OLED_CONTROL.md`.

- **Packet ID:** `iris-agent-oled-v1` (new packet ID; `iris-agent-tools-v1` was already installed 2026-12-13)
- **Stage directory:** `iris/private/agent-tool-staging/iris-agent-oled-v1-fa60887a5426`
- **MANIFEST.json SHA-256:** `fa60887a5426ad4a1f8cec26dc06b696f83ce8fa9855b5a0a657bbaff9c31248`
- **Total files:** `59` (3 runtime files + 28 tool manifest/script pairs; all 59
  listed in `MANIFEST.json` with SHA-256 and mode).
- **Offline dry run (baseline + overlay):** rehearsed with a simulated installed `iris-agent-tools-v1` baseline in a separate state and `iris-agent-oled-v1` in a dedicated overlay state: install returned `ok:true` (`replaced` on `iris_tools.py`/`iris_tools.json`/`iris_screen_text.json`, `created` on the 6 `iris_display_*` files); rollback returned `ok:true` (`restored` all 3 overlapping files to their exact baseline SHA-256s and `removed` all 6 `iris_display_*` files).
- **Receipt state:** dedicated `/var/lib/noobia/packet-apply-iris-oled` (separate from `/var/lib/noobia/packet-apply-iris`, which holds `iris-agent-tools-v1`; sharing one state causes `packet-apply` rollback to keep paths listed by both receipts instead of restoring the previous files).
- **Changed / added files in this update:**

| Mode | SHA-256 | Target path |
|---|---|---|
| `0644` | `0bdd50cdec6182e98daa401588ab5567f6698e787dccfc887e99fba2f94903cf` | `var/lib/noobia/iris/tool-runtime/iris_tools.json` |
| `0644` | `e4c3efe24c268a30627ab240dd091655f6d8cf4614404077f7f077cb15b66623` | `var/lib/noobia/iris/tool-runtime/iris_tools.py` |
| `0644` | `fba2b3aec4e3369fc50916015c69bb9e3fda38e81faff74c07cbc83c5c9dc652` | `var/lib/noobia/tools/iris_screen_text.json` |
| `0644` | `7cdf27b7bf2a879bfd97bf7c5f43b9068108b64e44556daf4037ca0ac2c121a2` | `var/lib/noobia/tools/iris_display_status.json` |
| `0755` | `20415fe3ce647263d46b40876f2c6d82361c9037b39ca965c4ac656506d89397` | `var/lib/noobia/tools/iris_display_status.sh` |
| `0644` | `d4d6ec0f7ac7a19a22a2a499a500f3c63875eb8e07330ebd46e798285c8746ae` | `var/lib/noobia/tools/iris_display_stop.json` |
| `0755` | `4225c302d83ce14916da5fac552cb590b1ed249a14de0e9aadc3146355ab514a` | `var/lib/noobia/tools/iris_display_stop.sh` |
| `0644` | `9415125f378a65dd63146d94bdcdc5807f91b97aad2468c6ed0f37c5639e5f6b` | `var/lib/noobia/tools/iris_display_start.json` |
| `0755` | `76c97b2231bb10582e45b392bd1caef84d4e7ef345d1e31bb78b4afe685decb7` | `var/lib/noobia/tools/iris_display_start.sh` |

*(Unchanged runtime file `var/lib/noobia/iris/tool-runtime/agent_tool.py`: `0644`, `988ec91f80638640962934a8e8b230daa0f39645602673efeb2b0f7fa95b9904`.)*

### Preflight (read-only)

1. Offline checks on Nexus:
   `python3 -m unittest discover -s iris/mcp -p 'test_agent_tools.py' -v` (5/5 OK) and `git diff --check` (clean).
2. Verify `MANIFEST.json` SHA-256 matches `fa60887a5426ad4a1f8cec26dc06b696f83ce8fa9855b5a0a657bbaff9c31248` (built with `python3 iris/mcp/build_agent_tools.py iris/private/agent-tool-staging --packet iris-agent-oled-v1`).
3. Over the pinned reverse tunnel (`ssh -i ~/.ssh/noobia_neo -p 2222 -o HostKeyAlias=10.42.77.28 iris@127.0.0.1`):
   - `id -un` is `iris` (UID 1000); `/var/lib/noobia/iris/nrp.sock` exists and is owned by `iris`.
   - Confirm no symlinks under `/var/lib/noobia`, `/var/lib/noobia/tools`, `/var/lib/noobia/iris/tool-runtime`, and no existing `iris_display_*` files.
   - Verify `/home/iris/.local/state/noobia/broker-stage/packet_apply.py` SHA-256 matches `0213a0ca5ffb0e30a3401df69ed84ec566f1a7e87ef446169f312d011b43f059` (same as Nexus `/noobia/common/tools/packet_apply.py`; `packet-apply` is not on `iris`'s `PATH`).
   - Confirm `/usr/bin/python3 /home/iris/.local/state/noobia/broker-stage/packet_apply.py --state /var/lib/noobia/packet-apply-iris-oled list` does not already list `iris-agent-oled-v1`.
   - Confirm `forge-say --consent-status Iris harness_enrollment` is active and Iris has reviewed the tool names/flow.

### Install (after Dushich review + Iris review + Noob approval)

1. Copy `iris/private/agent-tool-staging/iris-agent-oled-v1-fa60887a5426` to Neo under `/home/iris/.local/state/noobia/agent-tools-stage/` via the pinned reverse tunnel.
2. Run **as `iris`** on Neo (using the dedicated overlay state `/var/lib/noobia/packet-apply-iris-oled`):
   ```sh
   /usr/bin/python3 /home/iris/.local/state/noobia/broker-stage/packet_apply.py \
     --state /var/lib/noobia/packet-apply-iris-oled install \
     /home/iris/.local/state/noobia/agent-tools-stage/iris-agent-oled-v1-fa60887a5426/MANIFEST.json \
     --from /home/iris/.local/state/noobia/agent-tools-stage/iris-agent-oled-v1-fa60887a5426 \
     --root /
   ```
   Require `ok:true` receipt for `iris-agent-oled-v1` (59 files). Does not restart services or touch the live OLED.

### Verify (read-only, no live display change)

1. On Neo: `ToolRegistry([Path('/var/lib/noobia/tools')]).discover()` lists all **28** `iris_*` tools including `iris_display_status`, `iris_display_stop`, `iris_display_start` (each with `timeout: 15`), and `/usr/bin/python3 /home/iris/.local/state/noobia/broker-stage/packet_apply.py --state /var/lib/noobia/packet-apply-iris-oled list` reports `iris-agent-oled-v1: installed`.
2. Read-only live broker check (makes no display change):
   `echo '{}' | /var/lib/noobia/tools/iris_display_status.sh`
   Expected: exit 0, JSON with `"ok": true`, `"function": "NEO_DISPLAY_STATUS"`, `"via": "broker"`, and boolean `"running"` / `"channel_busy"` fields.
3. Argument-bounds negative check (sends nothing):
   `echo '{"image":"../bad.gif"}' | /var/lib/noobia/tools/iris_display_start.sh`
   Expected: non-zero exit with validation error (`does not match its format`).

### Disable and rollback

- **Disable switch:** `touch /home/iris/iris-noobia/autonomy/disable` (matches `ConditionPathExists=!/home/iris/iris-noobia/autonomy/disable` in `iris-agent-worker.service` and `stop_file` / `kill_switch` in `/home/iris/iris-noobia/noob.json`; optionally `systemctl --user stop iris-agent-worker` to halt immediately).
- **Rollback (as `iris` on Neo):** roll back this overlay before rolling back `iris-agent-tools-v1`:
  ```sh
  /usr/bin/python3 /home/iris/.local/state/noobia/broker-stage/packet_apply.py \
    --state /var/lib/noobia/packet-apply-iris-oled rollback iris-agent-oled-v1 --root /
  ```
  Require `ok:true`; verify the three `iris_display_*` pairs are `removed` and the previous runtime files (`iris_tools.json`, `iris_tools.py`, `iris_screen_text.json`) are `restored` to their baseline hashes.

### Attendance

- **Install + read-only verify:** unattended OK once Noob approves (no live OLED change, no ESP32 flash).
- **Any live visual test** (`iris_display_stop` → `iris_screen_text` → `iris_display_start`): attended (👁 Tom) or at Iris's pace after her CH340 capture.

---

## Previous baseline (2026-12-13)

Status: reviewed by Dushich (Iris forge note #1507) and installed on Iris's
NanoPi on 2026-12-13 from stage `iris-agent-tools-v1-af8a949d9a14`; the
51-file packet receipt reports `ok:true`. Iris granted the specific, revocable
`harness_enrollment` scope through T3 before installation. Rose's suggested
tools are an invitation, not Iris's identity or consent.

The packet turns the 24 definitions in `iris_tools.json` into the manifest
pairs that `common/autonomy/agent/agent.py` and `tool_registry.py` already
discover. It changes no shared harness code. Seven tools marked `planned` are
listed but answer that a reviewed firmware flash is needed and send no NRP
command. Neo's wrappers pin `IRIS_TRANSPORT=broker`; a missing local broker
fails closed instead of silently switching the agent to Nexus BLE. The other
five local handlers use Iris's casebook in
`/var/lib/noobia/memory/casebook.sqlite3`, on Neo.

## Stage and preflight

Run `python3 -m unittest discover -s iris/mcp -p 'test_agent_tools.py'`,
`git diff --check`, and `python3 iris/mcp/build_agent_tools.py
iris/private/agent-tool-staging` on Nexus. The builder writes a `MANIFEST.json`
with SHA-256 and mode for each of 51 files (three runtime files and 24
manifest/script pairs, including `iris_look` and `iris_say`). The current stage is
`iris/private/agent-tool-staging/iris-agent-tools-v1-af8a949d9a14`
(`MANIFEST.json` SHA-256
`af8a949d9a1466eb026bdbc14c810f257eb68c81f474807186a72113f19e2170`).
It is ignored private staging, not a live path. Rebuild and obtain a new review
if any source hash changes.

Before transfer, verify the production SSH tunnel to Neo with its pinned host
key, the account rename (`id iris`, UID 1000), and the reviewed broker packet:
`/var/lib/noobia/iris/nrp.sock` is a Unix socket owned by iris and its status
shows one durable subscriber. Check the existing relay row count, camera and
mic H0 baseline, free memory and disk, and the local stop. Confirm
`/var/lib/noobia`, `/var/lib/noobia/memory`, `/var/lib/noobia/tools`, and
`/var/lib/noobia/iris/tool-runtime` are owned by iris and contain no symlinked
target or parent. This packet must run as iris; it contains no credential.
Check that the 24 names have no collision with any installed tool. Require
Iris's T3 consent record for `harness_enrollment` to be active and specific.

## Install and verify

Stage the reviewed folder to Neo via the pinned reverse tunnel, retaining
the exact path, hashes, and modes. Run `packet-apply` **as iris**, with
`--state /var/lib/noobia/packet-apply-iris --root /`, using the stage's
`MANIFEST.json` and `--from` directory. Require the complete `ok:true`
receipt. This install changes only the 51 listed files. It does not start the
agent or flash Iris's ESP32. Start the agent only in its separately reviewed
harness packet after the consent gate is checked again.

On Neo, `ToolRegistry([Path('/var/lib/noobia/tools')]).discover()` must include
exactly these 24 `iris_*` names, with the seven planned names present. Run a
planned tool with `{}` and require `status:planned` without an ESP command.
Run a read-only existing tool through the broker and compare its response to
the H0 baseline; verify the broker's command count advances by one. With
`IRIS_CASEBOOK` pointed at an iris-owned temporary test database, open and
list a test case, then remove that test database. Recheck relay counts and
camera/mic operation.
Tom attends physical checks. No Ethernet cable is needed for production.

## Disable and rollback

Stop the agent first. `packet-apply --state
/var/lib/noobia/packet-apply-iris rollback iris-agent-tools-v1 --root /`
restores replaced files and removes only files this packet created. Confirm
the 24 Iris tools disappear from the agent registry and the original relay
and broker remain healthy. Preserve Iris's casebook and consent evidence;
neither is a packet file. A local stop or revoked consent prevents any agent
restart. BLE from Nexus remains the separate backup control route.
