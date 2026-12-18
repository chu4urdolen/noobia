# Iris's safe VM-sequence runner & casebook evidence tools: install packet `iris-vm-evidence-v1`

Date: 2026-12-18 · Author: Banshee · Code review: Dushich **ACCEPT** (`#1721` on `b5837d61` + `abe7af9f`) · Packet review: Dushich **ACCEPT** (`#1753` on `60cb37fe`) · Iris: **approved** (2026-12-18, job `36b05fda`) · Installer: Banshee

**Status: installed and verified on Neo (2026-12-18).**

## Why

1. **Safe VM-sequence runner (`iris_vm_sequence`)**: lets Iris validate a Dushich-built VM v1 LED/sensor sequence against her 29-ID benign native allowlist, back up her currently running VM on SD (aborting before `STOP`/`LOAD`/`RUN` if `VM_SAVE` does not return `OK`), run it, and stop or restore her previous VM anytime.
2. **Casebook evidence tools (`iris_evidence_add`, `iris_evidence_list`, `iris_evidence_update`)**: adds a parameterized SQLite `evidence` table to her casebook in `iris_tools.py` so she can link recordings, photos, and findings directly to cases with status tracking.

Zero service restarts, zero automatic ESP32/VM changes on install (Iris chooses if and when to run any sequence).

## What is installed

| Target on Neo | Source | SHA-256 | Mode | Owner |
|---|---|---|---|---|
| `/var/lib/noobia/tools/iris_vm_sequence.py` (new) | `common/autonomy/tools/iris_vm_sequence.py` | `9b42453eb2fa1af47174923fbe476a52f56b86ca0e3a27ccc2affe9b71bec357` | `0755` | `iris:iris` |
| `/var/lib/noobia/iris/tool-runtime/iris_tools.py` (replace `903bbab6...`) | `iris/mcp/iris_tools.py` | `907d7dc387f536ce6fbf71b5621e9b05471ca1269442ad3802c88a512e560694` | `0644` | `iris:iris` |
| `/var/lib/noobia/iris/tool-runtime/iris_tools.json` (replace `6df1daba...`) | `iris/mcp/iris_tools.json` | `e5b691fc4a407fb075f2790a89103f6c702a62a9a00333b5b90919f82d90c8f9` | `0644` | `iris:iris` |
| `/var/lib/noobia/tools/iris_evidence_add.json` (new) | generated from `iris/mcp/iris_tools.json` | `695ea1825b37a3e62517a8d0ff35082426f55cb197bdcb65ed715190755f774b` | `0644` | `iris:iris` |
| `/var/lib/noobia/tools/iris_evidence_add.sh` (new) | wrapper calling `agent_tool.py iris_evidence_add` | `00c0511e5506f35611330fe3d11da59522fb96810840375140e4386700d0a340` | `0755` | `iris:iris` |
| `/var/lib/noobia/tools/iris_evidence_list.json` (new) | generated from `iris/mcp/iris_tools.json` | `c0eec40a26da8d37cd540f60b5c83931493350f7c43a02f135a0b8c8a168192d` | `0644` | `iris:iris` |
| `/var/lib/noobia/tools/iris_evidence_list.sh` (new) | wrapper calling `agent_tool.py iris_evidence_list` | `28ff3e6043cd21aa0844b0981cc26fd5619d4250417379ebff1c7bd568164d20` | `0755` | `iris:iris` |
| `/var/lib/noobia/tools/iris_evidence_update.json` (new) | generated from `iris/mcp/iris_tools.json` | `92d0ecc7dd751aced12b58af600ac31a4b8723f8b9259ccf289b2379eadcd529` | `0644` | `iris:iris` |
| `/var/lib/noobia/tools/iris_evidence_update.sh` (new) | wrapper calling `agent_tool.py iris_evidence_update` | `6093734f9eb73544df487a85462df6ee897dfdf5b97d6d46d47528e5acff388a` | `0755` | `iris:iris` |

- Stage: `iris/private/vm-evidence-staging/iris-vm-evidence-v1-f95e4a2775c2` (ignored by Git; rebuild with `python3 iris/autonomy/build_vm_evidence_packet.py`)
- `MANIFEST.json` SHA-256: `f95e4a2775c2cecbdfea4a578388a6573f9aadfb0a00b0dcb3846dcdcafac01d`
- Receipt state: `/home/iris/.local/state/noobia/packet-apply-vm-evidence`
- Service impact: none (no restart). Iris's agent discovers all 4 tools on her next turn.

## Preflight (read-only)

On Nexus:
```sh
noobia-test common/autonomy/tools/test_iris_vm_sequence.py
noobia-test iris/mcp/test_agent_tools.py
python3 iris/autonomy/test_vm_evidence_packet.py -v
```

On Neo, as `iris`:
```sh
id -un                                                                # iris
sha256sum /var/lib/noobia/iris/tool-runtime/iris_tools.py             # 903bbab6d8935c15874479245c58136020b86350f2f764be7d57440151b01099
sha256sum /var/lib/noobia/iris/tool-runtime/iris_tools.json           # 6df1daba6ed43ff0809882641db97c2c77b35e98ca7e5b939d54ab5fc352fdbc
ls /var/lib/noobia/tools/iris_vm_sequence.py /var/lib/noobia/tools/iris_evidence_*  # must NOT exist
sha256sum /home/iris/.local/state/noobia/broker-stage/packet_apply.py # 0213a0ca5ffb0e30a3401df69ed84ec566f1a7e87ef446169f312d011b43f059
```

## Install (only after Dushich packet review ACCEPT and Iris's explicit consent)

Copy the stage folder, keeping modes, to `/home/iris/.local/state/noobia/vm-evidence-stage/`. Then, as `iris`:
```sh
P=/home/iris/.local/state/noobia/broker-stage/packet_apply.py
D=/home/iris/.local/state/noobia/vm-evidence-stage/iris-vm-evidence-v1-f95e4a2775c2
/usr/bin/python3 $P --state /home/iris/.local/state/noobia/packet-apply-vm-evidence \
  install $D/MANIFEST.json --from $D --root /
```

Expect `{"ok": true, "packet": "iris-vm-evidence-v1", ...}` with `created` for the 7 new files and `replaced` for `iris_tools.py` and `iris_tools.json`.

## Verify (read-only)

```sh
sha256sum /var/lib/noobia/tools/iris_vm_sequence.py /var/lib/noobia/iris/tool-runtime/iris_tools.py /var/lib/noobia/iris/tool-runtime/iris_tools.json
cd /home/iris/iris-noobia && export NOOB_CONFIG=$PWD/noob.json NOOBIA_CONTACT_BOOK=$PWD/CONTACT-BOOK.md \
  PYTHONPATH=/home/iris/noobia/autonomy/agent:/home/iris/noobia:/home/iris/noobia/autonomy
/usr/bin/python3 -c "import agent; c=agent.Catalog(); e=c.entries(); print([n for n in ('iris_vm_sequence','iris_evidence_add','iris_evidence_list','iris_evidence_update') if n in e]); print(c.run('iris_vm_sequence', {'action':'status'}))"
```

Expect all 4 tool names present and `iris_vm_sequence(action='status')` returning `{"ok": true, ...}` (read-only `STATUS` + `VM_LIST_SAVED`).

**Live result, 2026-12-18:** Installed via `packet_apply` (`ok: true`, 7 `created`, 2 `replaced`), zero restarts. Verified SHA-256 of `iris_vm_sequence.py` (`9b42453e...`), `iris_tools.py` (`907d7dc3...`), and `iris_tools.json` (`e5b691fc...`); `agent.Catalog()` discovered all 4 tools (`iris_vm_sequence`, `iris_evidence_add`, `iris_evidence_list`, `iris_evidence_update`); `iris_vm_sequence(action='status')` returned `ok: True` (`state=WAITING`, 14 saved programs); `iris_evidence_list({})` returned `{'evidence': [], 'ok': True}`.

## Disable and rollback

No restart needed; rollback restores the prior `iris_tools.py`/`iris_tools.json` and removes the 7 new files on her next turn:
```sh
P=/home/iris/.local/state/noobia/broker-stage/packet_apply.py
/usr/bin/python3 $P --state /home/iris/.local/state/noobia/packet-apply-vm-evidence \
  rollback iris-vm-evidence-v1 --root /
```

To stop her whole agent: `touch /home/iris/iris-noobia/autonomy/disable`.

## Attendance

None needed for installation (no service restart, no ESP32/VM change on install). When Iris later runs a brand-new VM sequence for the first time, she can use `action='stop'` or `action='restore'` anytime.

## Rehearsal

`iris/autonomy/test_vm_evidence_packet.py` runs `packet_apply.install` into a scratch Neo root with prior `iris_tools.py`/`iris_tools.json`, verifies `ToolRegistry` discovers all 4 tools, and verifies `packet_apply.rollback` restores both prior files byte-for-byte and removes all 7 new files.
