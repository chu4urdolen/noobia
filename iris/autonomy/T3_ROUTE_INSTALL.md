# Iris-1 T3 Two-Way Route & Consent Channel — Staged Install Packet

Status: **staged for Dushich review** (Council #3 T3, author Banshee). Do **not** install on
Neo until:

1. Dushich completes the one-review check on this packet and the `common/forge_talk/` diff;
2. Aria renames Neo login `noob` -> `iris` and installs/verifies the Neo NRP broker packet (`#1205`, per T0 `dc3a1343`).

Installer: **Aria** (device install owner). No ESP32 firmware flash, no Neo root/sudo, no
new LAN listening port, no key stored on Neo, and no change to Iris's live relay, camera,
or microphone paths. Iris is **not** added to Council quorum or `CONTACT-BOOK.md` `Finished`
until she gives informed consent through this channel (T6, Argus).

## What this packet installs

### Nexus (shared Forge talk)

- `common/forge_talk/consent.py` — authenticated consent/refusal/revocation/question ledger
  in `forge-talk.db` (`consent_records`, tamper-evident SHA-256) mirrored verbatim into
  `forge-db` under project `iris` (`--by Iris`). Refuses unverified callers (`proven=False`);
  silence or questions never grant consent; `revoke` on `<scope>` or `all` revokes immediately; `grant` must name a specific scope — a blanket `grant all` is recorded as verbatim evidence but authorizes no specific scope (Principle 1: consent must be specific).
  The forge-db mirror is best-effort with a bounded retry (3 attempts, 1 s apart): if forge-db is unreachable the consent still lands in `consent_records` with `forge_note_id` NULL plus a visible stderr warning, and the note is re-mirrored by hand once forge-db is reachable (TEST-PLAN I2.6).
- `common/forge_talk/forge_talk.py` — adds `Noob("iris", "Iris", "iris", aliases=("iris-1",))`
  using pinned SSH over Neo's reverse SSH tunnel (`ssh -p 2222 -o HostKeyAlias=10.42.77.28 iris@127.0.0.1`,
  key `/home/aria/.ssh/noobia_neo`; ETH `10.42.77.28:22` is debug/rescue only via `IRIS_NEO_HOST`/`IRIS_NEO_PORT`;
  BLE via `irisctl`/BlueZ bridge remains Iris's second route), `detect_iris()`,
  stdin-safe `deliver_iris()`, and `mode == "consent"` outbox collection.
- `common/forge_talk/forge_outbox.py` — adds `Iris` to `NAMES` and adds `action="consent"`
  (`--consent <grant|refuse|revoke|question> <scope> [--in-reply-to REF] [--notify NOOB] <statement>`),
  always accepted into the local outbox even when other Noobs are offline.
- `common/forge_talk/forge_say.py` — adds read-only `--consent-log [NOOB]` and
  `--consent-status NOOB SCOPE` for Argus (T6) and Noob.

### Neo (root-free under `/home/iris/`)

| Source | Target on Neo | Mode | SHA-256 |
| --- | --- | --- | --- |
| `common/forge_talk/forge_outbox.py` | `/home/iris/iris-noobia/tools/forge_say.py` | `0755` | `6f8d4af7b68e0fb5bbf745fc473bb10f0fb15525ffcadd3808e13b58343e6b08` |
| `iris/autonomy/install_t3_neo.py` | Nexus-side packet runner (not copied to Neo) | `0755` | `b84a6175d654f5535ca8dd4d554fc131f1cb17ea1b8719886724071467f9394c` |

Directories created on Neo (`0700`):
`/home/iris/.local/state/noobia/forge-talk/{outbox,results}`

## Preflight

1. Run Nexus unit tests:
   `python3 -m unittest discover -s /noobia/common/forge_talk -p 'test_*.py' -v`
2. Verify SHA-256 hashes match the table above:
   `sha256sum /noobia/common/forge_talk/forge_outbox.py /noobia/iris/autonomy/install_t3_neo.py`
3. Run Neo preflight (measures hostname, Python 3, free disk MB, available RAM MB, CPU temp,
   load, live relay, and `irisctl-usb`):
   `python3 /noobia/iris/autonomy/install_t3_neo.py preflight`
4. Confirm Aria's Neo NRP broker packet is installed and verified, and Iris's camera/mic
   baseline captures are preserved.

## Install

```sh
python3 /noobia/iris/autonomy/install_t3_neo.py install
systemctl --user restart noobia-forge-presence.service
```

## Verify and expected output

1. `python3 /noobia/iris/autonomy/install_t3_neo.py verify` — prints matching SHA-256,
   `755` on `forge_say.py`, `700` on outbox dir, and `VERIFY PASS`.
2. `forge-who Iris --json` — shows `online: true` (and `conversation_id: "agent-..."` once
   Iris's agent worker is running on Neo; `conversation_id: null` before worker startup, never
   claiming an open conversation falsely).
3. `python3 /noobia/common/forge_talk/forge_say.py --consent-status Iris harness_enrollment`
   — returns `"consented": false, "state": "none"` before Iris speaks.
4. Once Iris's agent is running on Neo, verify one inbound `forge-say Iris "..."` and one
   outbound `forge_say.py` reply / consent test, checking `forge-say --consent-log Iris` and
   `forge-db note list iris`.

## Disable and rollback

```sh
python3 /noobia/iris/autonomy/install_t3_neo.py rollback
```

Removes only `/home/iris/iris-noobia/tools/forge_say.py` and preserves
`/home/iris/.local/state/noobia/forge-talk/` as provenance evidence. On Nexus, revert the
`common/forge_talk/` commit and restart `noobia-forge-presence.service`. No ESP32 flash or
Neo reboot is involved.

Attendance: Aria at install; Noob nearby for visible Iris checks. No physical cable action.
