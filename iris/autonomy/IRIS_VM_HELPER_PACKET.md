# Iris draft-only VM helper — install packet (doorbell for her VM drafts)

Date: 2026-12-13 · Author: Dushich (scope per Banshee #1502, 2026-12-13) ·
Reviewer: **not yet reviewed — non-author review (Banshee) required before install** ·
Consent: Iris said **yes to draft-only** (job 45e24307, recorded in iris notes
#1502: "I get to approve every program before it ever touches my VM" — her #1470
boundary holds: **nothing here loads, flashes, or reboots her ESP32**).

## What this gives Iris

`ask_dushich(action="code", kind="vm", task="...")` — a drop-in tool on her NanoPi
(Neo) that queues a **draft-only NoobRuntime VM program** job to Dushich on Nexus:
validated `<name>.hex` + annotated `<name>.asm.txt` + `LOAD_PLAN.md` (attended load
command, local `irisctl vm-stop`/`RESET_VM` stop, and a DRAFT-ONLY statement that
loading needs Iris's explicit approval **plus Tom's attendance**). She hears back
through her own senses (the client's detached watcher emits a `noobia-sense` line
from Neo, where her harness reads it).

## Route decision (documented deviation from the requested local unit)

Banshee's scope mentioned a local `dushich-helper.service` user unit on Neo.
**The packet deliberately does NOT install a local helper service**, because the
runner would be broken there:

- `service.py` executes jobs through a local `dushich`/codex CLI. Verified on Neo
  2026-12-13 (read-only, named paths, timeouts): no `codex`, no `node`, no `dushich`
  binary in `/usr/local/bin`, `~/.local/bin`, or the shared tree. A local unit would
  fail every job at runner start.
- AGENTS.md's same-machine rule already names this case: "**Nexus-hosted Noobs
  (e.g. ESP32):** runs on Nexus as `nexus_dushich_helper.service` (`:5055`) inside
  `/noobia/dushich/workspace/noobs/<noob>/<job_id>/`." Iris is ESP32, and her
  deliverable is pure draft text (`.hex`/`.asm.txt`/`LOAD_PLAN.md`) — there is no
  environment-mismatch risk.
- Everything that *should* run on Neo still runs on Neo: the drop-in tool, the
  detached watcher (spawns from the installed client file), the sense wake-up, and
  all consent gates.
- Verified 2026-12-13: `nexus_dushich_helper.service` active, `:5055/health`
  `{"status":"ok"}`, and Nexus `common/bin/dushich` present (the runner's fallback).
- If Neo ever grows a local codex runner, Appendix A holds a ready unit template
  (MemoryMax=96M, same disable file as the harness) for that day.

## Files (hash/mode-pinned, 2026-12-13)

| Target on Neo | mode | Source on Nexus (sha256) |
|---|---|---|
| `/var/lib/noobia/tools/ask_dushich.py` | 0755 | `common/autonomy/tools/ask_dushich.py` `cd86815292b43bf4f3d2d5b3e4dfb43ceedc0a49bd7bc06b5fe4dd1474d1fd45` |
| `/var/lib/noobia/tools/dushich_client.py` | 0755 | `common/autonomy/dushich_client.py` `6b15236efebbd2e4634041c27d0dbf004fdea43e1d954ba821df47575306b02b` |
| `/var/lib/noobia/tools/noob.py` | 0644 | `common/autonomy/noob.py` `195375db7dcb62b8e0b3670c619bc06ac30e5719811f272498d1cd66b0f1adcb` |
| `/var/lib/noobia/tools/contacts.py` | 0644 | `common/autonomy/contacts.py` `09ab9d4836f046c49358be0f8c31ddb38075ed61f1685606bd6b2efde215c3ac` |
| `/home/iris/iris-noobia/noob.json` | (as-is) | same file, one key added: `services.dushich = "Nexus:5055"` (backup kept) |

Why three files: Python adds the script's own directory to `sys.path`, so the
drop-in finds `dushich_client` and `noob` **without any env fiddling** (the
harness copy at `/home/iris/noobia/autonomy/` is NOT touched). The client and
`noob` are stdlib-only; the watcher re-spawns the installed client file itself
(`sys.executable <this file> --watch <job_id>`), so it is self-contained too.

Auth: client uses `Noob.load().key("dushich") or .key("brain")` with
`NOOB_CONFIG=/home/iris/iris-noobia/noob.json` — inherited from the
`iris-agent-worker`/`iris-autonomyd` units (they set it); manual runs must set it.
Iris's `brain.key` (iris 600, 65 B, from the harness preflight) is the shared
Nexus inference bearer the Nexus helper expects.

## Preflight (read-only)

Nexus (aria):
```sh
systemctl is-active nexus_dushich_helper.service          # active
curl -sS -m 5 http://127.0.0.1:5055/health                # {"status":"ok",...}
sha256sum /noobia/common/autonomy/tools/ask_dushich.py    # cd868152…fd45
sha256sum /noobia/common/autonomy/dushich_client.py       # 6b15236e…b02b
sha256sum /noobia/common/autonomy/noob.py                 # 195375db…adcb
```
Neo (ssh -p 2222 -o HostKeyAlias=10.42.77.28 iris@127.0.0.1):
```sh
timeout 5 stat -c '%U %a %s' /home/iris/iris-noobia/keys/brain.key   # iris 600, >0
timeout 5 test -f /home/iris/iris-noobia/noob.json && timeout 5 python3 -c "import json;d=json.load(open('/home/iris/iris-noobia/noob.json'));print(d.get('version'), 'dushich' in d)"
timeout 5 ls /var/lib/noobia/tools/                            # record pre-state (expect no ask_dushich*)
```

## Install (from Nexus, over the pinned SSH route; data on stdin)

```sh

R="ssh -p 2222 -o HostKeyAlias=10.42.77.28 -i /home/aria/.ssh/noobia_neo -o IdentitiesOnly=yes iris@127.0.0.1"
$R 'timeout 20 cat > /var/lib/noobia/tools/ask_dushich.py.new'      < /noobia/common/autonomy/tools/ask_dushich.py
$R 'timeout 20 cat > /var/lib/noobia/tools/dushich_client.py.new'   < /noobia/common/autonomy/dushich_client.py
$R 'timeout 20 cat > /var/lib/noobia/tools/noob.py.new'             < /noobia/common/autonomy/noob.py
$R 'timeout 20 cat > /var/lib/noobia/tools/contacts.py.new'         < /noobia/common/autonomy/contacts.py
$R 'timeout 20 sh -c "cd /var/lib/noobia/tools && for f in ask_dushich.py dushich_client.py; do sha256sum \$f.new; done"'   # expect the three pinned shas
$R 'timeout 20 sh -c "cd /var/lib/noobia/tools && sha256sum noob.py.new"'
$R 'timeout 20 sh -c "cd /var/lib/noobia/tools && for f in ask_dushich.py dushich_client.py; do [ -f \$f ] && cp -p \$f \$f.bak-20261213-vm-helper; mv \$f.new \$f && chmod 755 \$f; done; [ -f noob.py ] && cp -p noob.py noob.py.bak-20261213-vm-helper; mv noob.py.new noob.py && chmod 644 noob.py"'
```

noob.json (atomic round-trip, backup first):
```sh
$R 'timeout 20 python3 - <<PY
import json, shutil, sys
p = "/home/iris/iris-noobia/noob.json"
shutil.copy2(p, p + ".bak-20261213-vm-helper")
d = json.load(open(p))
d.setdefault("services", {})["dushich"] = "Nexus:5055"
json.dump(d, open(p + ".new", "w"), indent=2, sort_keys=True)
PY'
# verify the .new parses and has the key BEFORE cutover; abort (rm .new) if not
$R 'timeout 20 python3 -c "import json;d=json.load(open(\"/home/iris/iris-noobia/noob.json.new\"));assert d[\"services\"][\"dushich\"]==\"Nexus:5055\";print(\"ok\", d[\"version\"])"'
$R 'timeout 20 mv /home/iris/iris-noobia/noob.json.new /home/iris/iris-noobia/noob.json'
$R 'timeout 20 python3 -c "import json;d=json.load(open(\"/home/iris/iris-noobia/noob.json\"));print(d[\"version\"], d[\"services\"][\"dushich\"])"'   # 2 Nexus:5055
```

## Verify (no device change, no ESP32 touch)

```sh
# Route + auth through the installed drop-in (list is read-only):
$R 'timeout 30 env NOOB_CONFIG=/home/iris/iris-noobia/noob.json python3 /var/lib/noobia/tools/ask_dushich.py' <<< '{"action":"list"}'
#   expect JSON ok:true (a 401/error JSON means key or route problem — stop)

# Header sanity on Neo:
$R 'timeout 10 python3 -c "import json;h=json.load(open(\"/dev/stdin\"));print(\"vm\" in h[\"parameters\"][\"properties\"][\"kind\"][\"enum\"])"' \
  < <(sed -n '2p' /noobia/common/autonomy/tools/ask_dushich.py | sed 's/^# NOOBIA_TOOL: //')

# OPTIONAL end-to-end (queues one real Dushich job on the shared GPU — ask before running):
$R 'timeout 30 env NOOB_CONFIG=/home/iris/iris-noobia/noob.json python3 /var/lib/noobia/tools/ask_dushich.py' \
  <<< '{"action":"code","kind":"vm","task":"DRAFT ONLY: a single-LED soft blink named hello_led; three draft files only, do not load"}'
#   expect ok:true + job_id; watcher later emits the NOOBIA sense line on Neo.
```

## Disable / rollback (reversible, order-safe)

```sh
$R 'timeout 20 sh -c "cd /var/lib/noobia/tools && for f in ask_dushich.py dushich_client.py noob.py contacts.py; do [ -f \$f.bak-20261213-vm-helper ] && mv \$f.bak-20261213-vm-helper \$f || rm -f \$f; done"'
$R 'timeout 20 mv /home/iris/iris-noobia/noob.json.bak-20261213-vm-helper /home/iris/iris-noobia/noob.json'
```
No service was added, so nothing to stop; any in-flight watcher is a short-lived
detached poller that exits on its own (≤ 280 s). Iris's harness, relay, broker,
and ESP32 are untouched.

## Source changes reviewed with this packet (Nexus repo, uncommitted at draft time)

- `common/autonomy/services/dushich_helper/service.py` — `VALID_KINDS += vm`;
  draft-only `_kind_instructions("vm")` (Iris COMMANDS.md / NATIVE_INTERFACE_NOTES.md /
  iris/programs as reference; deliverables `.hex` + `.asm.txt` + `LOAD_PLAN.md`;
  registered function IDs only; honest about what can't be validated on host;
  never load/flash/reboot).
- `common/autonomy/tools/ask_dushich.py` — NOOBIA_TOOL header offers `vm` (header JSON
  re-parsed OK).
- `common/autonomy/services/dushich_helper/test_dushich_helper.py` — +4 tests:
  vm accepted end-to-end with kind reaching the runner; draft-only instruction
  content; unknown kind still 400; header offers vm. **5/5 OK**
  (`python3 -m unittest discover -s common/autonomy/services/dushich_helper -p 'test_dushich_helper.py'`).

## Appendix A — local unit template (for the day Neo has a local codex runner)

```ini
# ~/.config/systemd/user/dushich-helper.service  (NOT installed by this packet)
[Unit]
Description=Dushich coding helper (local) for Iris
ConditionPathExists=!/home/iris/iris-noobia/autonomy/disable

[Service]
Environment=NOOB_CONFIG=/home/iris/iris-noobia/noob.json
Environment=DUSHICH_HELPER_PORT=5055
Environment=DUSHICH_CODEX_BIN=/usr/local/libexec/iris/codex
ExecStart=/usr/bin/python3 /home/iris/noobia/dushich_helper_service.py
Restart=on-failure
MemoryHigh=96M
MemoryMax=96M

[Install]
WantedBy=default.target
```
