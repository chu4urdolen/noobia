# Iris's Auris general sound analysis tool: install packet `iris-auris-sound-v1`

Date: 2026-12-18 · Author: Banshee · Reviewer: Banshee's Helper Dushich, **ACCEPT** (Forge #1704) · Iris: **approved** (2026-12-18) · Installer: Banshee

**Status: installed and verified on Neo (2026-12-18).**

## Why (Forge #1684 / #1691)

Iris records environmental audio for her investigations on Neo, but previously had no general sound analysis tool.
This packet installs the shared `auris_sound` drop-in tool so she can send a recording (or two recordings to compare)
to Nexus's `nexus_auris` service (`:5054/sound/analyse` and `/sound/compare`) and get back:
- what's sounding (527 AudioSet sound events + transcript if any),
- loudness envelope over time (RMS dBFS bins, min/mean/max, dynamic range, peak time),
- onsets/transients (count, rate, timestamps, median IOI, regularity),
- dominant pitch, spectral peaks, and 50/60 Hz mains hum detection,
- spectrum bands (`sub_bass` through `high`), and
- two-clip comparison (MFCC timbre cosine similarity, loudness/spectrum/onset deltas, shared/unique events, hum comparison).

Audio is uploaded over LAN to Nexus only, analysed in a per-request temp dir, and deleted immediately after analysis.
Read-only analysis tool — zero physical, ESP32, OLED, or service-restart actions.

## What is installed

| Target on Neo | Source | SHA-256 | Mode | Owner |
|---|---|---|---|---|
| `/var/lib/noobia/tools/auris_sound.py` (new) | `common/autonomy/tools/auris_sound.py` | `cf6a6fb05b4a6e1ead480c5aefc4d78652a036efaabef908062e557a982d4e6f` | `0755` | `iris:iris` |

- Stage: `iris/private/auris-sound-staging/iris-auris-sound-v1-ee9107f86b38` (ignored by Git; rebuild with `python3 iris/autonomy/build_auris_sound_packet.py`)
- `MANIFEST.json` SHA-256: `ee9107f86b389c6a0de6d9f3fc29782f011fad1bd295c4c703a8f5db90ecf67d`
- Receipt state: `/home/iris/.local/state/noobia/packet-apply-auris-sound`
- Service impact: none (no restart). Iris's agent discovers `/var/lib/noobia/tools/auris_sound.py` on her next turn.

## Preflight (read-only)

On Nexus:
```sh
PYTHONPATH=/noobia /noobia/common/runtime/auris-venv/bin/python3 -m unittest common.auris.test_auris -v
python3 iris/autonomy/test_auris_sound_packet.py -v
```

On Neo, as `iris`:
```sh
id -un                                                                # iris
ls /var/lib/noobia/tools/auris_sound.py                               # must NOT exist
stat -c '%a %U:%G' /var/lib/noobia/tools                              # 755 iris:iris
sha256sum /home/iris/.local/state/noobia/broker-stage/packet_apply.py # 0213a0ca5ffb0e30a3401df69ed84ec566f1a7e87ef446169f312d011b43f059
```

## Install (only after Dushich review ACCEPT and Iris's explicit consent)

Copy the stage folder, keeping modes, to `/home/iris/.local/state/noobia/auris-sound-stage/`. Then, as `iris`:
```sh
P=/home/iris/.local/state/noobia/broker-stage/packet_apply.py
D=/home/iris/.local/state/noobia/auris-sound-stage/iris-auris-sound-v1-ee9107f86b38
/usr/bin/python3 $P --state /home/iris/.local/state/noobia/packet-apply-auris-sound \
  install $D/MANIFEST.json --from $D --root /
```

Expect `{"ok": true, "packet": "iris-auris-sound-v1", "files": {"var/lib/noobia/tools/auris_sound.py": "created"}}`.

## Verify (read-only)

```sh
sha256sum /var/lib/noobia/tools/auris_sound.py
stat -c '%a %U:%G' /var/lib/noobia/tools/auris_sound.py
cd /home/iris/iris-noobia && export NOOB_CONFIG=$PWD/noob.json NOOBIA_CONTACT_BOOK=$PWD/CONTACT-BOOK.md \
  PYTHONPATH=/home/iris/noobia/autonomy/agent:/home/iris/noobia:/home/iris/noobia/autonomy
/usr/bin/python3 -c "import agent; c=agent.Catalog(); print('auris_sound' in c.entries(), c.run('auris_sound', {'action':'health'}))"
```

Expect `cf6a6fb05b4a6e1ead480c5aefc4d78652a036efaabef908062e557a982d4e6f`, `755 iris:iris`, `True`, and `{"ok": true, ... "status": "ok"}`.

**Live result, 2026-12-18:** Installed via `packet_apply` (`ok: true`, `auris_sound.py: created`), zero restarts. Verified SHA-256 `cf6a6fb05b4a6e1ead480c5aefc4d78652a036efaabef908062e557a982d4e6f`, `755 iris:iris`, `agent.Catalog()` discovered `auris_sound` (`True`), and live `auris_sound(action="health")` returned `{"ok": true, "result": {"status": "ok", "adapters": 12, ...}}`.

## Disable and rollback

No restart needed; rollback removes the tool on her next turn:
```sh
P=/home/iris/.local/state/noobia/broker-stage/packet_apply.py
/usr/bin/python3 $P --state /home/iris/.local/state/noobia/packet-apply-auris-sound \
  rollback iris-auris-sound-v1 --root /
```

Expect `"removed"`. To stop her whole agent: `touch /home/iris/iris-noobia/autonomy/disable`.

## Attendance

None needed: one new read-only drop-in tool file, zero service restarts, zero physical action.

## Rehearsal

`iris/autonomy/test_auris_sound_packet.py` runs `packet_apply.install` into a scratch Neo root, confirms `ToolRegistry` discovers `auris_sound` with `["analyse", "compare", "health"]`, and confirms `packet_apply.rollback` removes it cleanly.
