# Iris Neo agent tools: staged T4 packet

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
