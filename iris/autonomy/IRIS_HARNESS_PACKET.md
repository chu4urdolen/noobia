# Iris-1 Stage I3/T4 Autonomy & Agent Worker — Staged Install Packet

Status: **staged for Dushich review** (author Banshee, 2026-12-13). No live service is
started by staging. No ESP32 flash, no root/sudo, no new LAN listening port, and no
change to `noob-neod`, udev/GPIO, or the relay.

## What this packet installs (root-free under `/home/iris/`)

Built by `iris/autonomy/build_harness_packet.py` into ignored
`iris/private/harness-staging/iris-harness-v1-dc1aecb5cc54/` (69 files,
`MANIFEST.json` SHA-256
`dc1aecb5cc54753e18abecaef58d52eea343d1e6663691e761dac507351c75dd`):

- Shared `common/autonomy/*.py` and subpackages (`agent/`, `memory/`, `sensekit/`,
  `senses/`, `reflex/`, incl. `#1204/#1372` durable pre-call `action_ledger.py` +
  `replay.py`) -> `/home/iris/noobia/autonomy/` (with `common/__init__.py` shim)
- Iris T1 sensekit readers (`iris/senses/readers.py`) -> `/home/iris/noobia/iris_readers.py`
- `CONTACT-BOOK.md` and provisional `AGENTS.md` -> `/home/iris/iris-noobia/`
- `noob.json` v2 (`brain: ["Nexus:8080/v1"]`, `model: "qwen3.8-27b"`,
  `aigel_enabled: false`, `replay_enabled: true`, `jobs: /home/iris/iris-noobia/jobs`,
  `tools.dir: /home/iris/iris-noobia/tools`, `tools.dropin_dir: /var/lib/noobia/tools`)
- T3 `forge_say` tool manifest & wrapper (`forge_say.json`, `forge_say.sh`) ->
  `/home/iris/iris-noobia/tools/`
- Launchers `iris-agent-worker`, `iris-autonomyd` -> `/home/iris/iris-noobia/bin/`
- Systemd **user** units (`~/.config/systemd/user/`):
  - `iris-agent-worker.service` (`MemoryHigh=96M`, `MemoryMax=128M`)
  - `iris-autonomyd.service` (`MemoryHigh=64M`, `MemoryMax=96M`)
  Both units guard on `ConditionPathExists=!/home/iris/iris-noobia/autonomy/disable`.

## Preflight

1. On Nexus: `python3 -m unittest discover -s /noobia/iris/autonomy -p 'test_harness_packet.py' -v`
   (4/4 OK, incl. isolated `python3 -I` import check) and `git diff --check`.
2. Verify `MANIFEST.json` SHA-256 matches `dc1aecb5cc54753e18abecaef58d52eea343d1e6663691e761dac507351c75dd`.
3. On Iris (`ssh -p 2222 -o HostKeyAlias=10.42.77.28 iris@127.0.0.1`):
   - Confirm `id iris` (UID 1000), `>= 256 MiB` free disk, no thermal alarm,
     `curl -sS http://192.168.100.106:8080/health` returns `{"status":"ok"}`.
   - Confirm Nexus inference key `/home/iris/iris-noobia/keys/brain.key` is provisioned
     out-of-band (from Nexus `/home/aria/.config/noobia/gpt-oss-20b.api-key`, never in Git
     or this manifest) and verify `stat -c '%U %a %s' /home/iris/iris-noobia/keys/brain.key`
     shows `iris 600` and size `> 0`.
   - Confirm T3 (`T3_ROUTE_INSTALL.md`) is installed (`forge_say.py` verified).
   - Confirm broker cutover (`BROKER_PACKET.md`) is complete and healthy.

## Two-phase install & activation

### Phase 1: Install files + start chat worker ONLY (for T3 invitation & consent)

```sh
mkdir -p /home/iris/iris-noobia/{jobs,memory,autonomy,keys}
chmod 700 /home/iris/iris-noobia/{jobs,memory,autonomy,keys}
test -s /home/iris/iris-noobia/keys/brain.key && stat -c '%U %a' /home/iris/iris-noobia/keys/brain.key
python3 /home/iris/.local/state/noobia/broker-stage/packet_apply.py \
  --state /home/iris/.local/state/noobia/packet-apply \
  install /home/iris/.local/state/noobia/harness-stage/iris-harness-v1-dc1aecb5cc54/MANIFEST.json \
  --from /home/iris/.local/state/noobia/harness-stage/iris-harness-v1-dc1aecb5cc54 \
  --root /
systemctl --user daemon-reload
systemctl --user enable --now iris-agent-worker.service
```

Do **NOT** enable `iris-autonomyd.service` yet. With Phase 1 running:
- `forge-who Iris --json` reports `online: true` and `conversation_id: "agent-..."`.
- Send Iris the invitation (`iris/invitation/README.md`) via `forge-say Iris ...`.
- Wait for Iris's own answer and consent record through `forge_say`.

### Phase 2: Full autonomy harness (ONLY after Iris grants `harness_enrollment`)

Verify first:
```sh
python3 /noobia/common/forge_talk/forge_say.py --consent-status Iris harness_enrollment
```
Must return `"consented": true`. Only then:
1. Validate config and senses wiring (`iris_env`, `iris_sound`, `iris_link`) with zero side effects:
   `/home/iris/iris-noobia/bin/iris-autonomyd --check` (must exit 0).
2. Install `iris-agent-tools-v1` (per `iris/mcp/AGENT_TOOLS_PACKET.md`, already staged).
3. Enable and start `iris-autonomyd.service`:
   `systemctl --user enable --now iris-autonomyd.service`

## Disable and rollback

Instant stop (no uninstall):
```sh
touch /home/iris/iris-noobia/autonomy/disable
systemctl --user stop iris-autonomyd.service iris-agent-worker.service
```

Full rollback (preserves Iris's `memory/`, `jobs/`, and `forge-talk/` history):
```sh
systemctl --user disable --now iris-autonomyd.service iris-agent-worker.service
python3 /home/iris/.local/state/noobia/broker-stage/packet_apply.py \
  --state /home/iris/.local/state/noobia/packet-apply \
  rollback iris-harness-v1 --root /
systemctl --user daemon-reload
```
