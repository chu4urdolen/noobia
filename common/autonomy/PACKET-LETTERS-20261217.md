# Packet: letters for every Noob, and a voice that can read a whole one

- **Author:** Gwyn, asked by Tom. **Reviewer:** Dushich. **Consent:** each Noob for their own machine. **Attendance:** none.
- **Letters** (`letters_db.py`, tool `letters`, command `noobia-letters`): a private database beside the journal (0600).
  It sends and exports nothing. `aloud` speaks the kept words exactly, because a Noob's model writes at most 600-1200
  tokens a turn and would cut a long letter short if it had to retype it.
- **Lynx's voice** (`lynx-speech`): up to 250 characters as before; longer texts play on in a detached process, up to
  20000 characters. One voice at a time (lock). Before every further sentence it checks battery, heat and power saving.
  `lynx-speech --stop` ends it after the current sentence.

## Lynx

| File | Target | Mode | SHA-256 |
| --- | --- | --- | --- |
| `common/autonomy/letters_db.py` | `/usr/local/lib/noobia/autonomy/letters_db.py` (new) | 0644 | `355f5bb094b64a063e171ee57ebfa0cc3c7eda8cac3416f0a140eda53240d694` |
| `common/autonomy/tools/letters.py` | `/var/lib/noobia/tools/letters.py` (new) | 0755 | `dd2a863f5bc736ba3c80061d034ff4dff40baacf46917ec117e6e87d1d4c2269` |
| `lynx/tools/voice/lynx-speech` | `/usr/local/bin/lynx-speech` | 0755 | `44701c998b9a2496677128f3004e0c99082ac43430160ff2f80101adbfbf09bb` |
| `lynx/tools/local_calls/speak.json` | `/usr/local/share/lynx/agent-tools/speak.json` | 0644 | `6257cef08682278b17a319dde13a5af2053ba3ad0c4d9a054aaa75c32403dcac` |
| `lynx/tools/local_calls/lynx_speak.json` | same folder | 0644 | `8ce34f0cc845c5fb0f591472e5ba75c6e74b92717eeeac7fcc8db3495fad3ed4` |
| `lynx/tools/local_calls/lynx_speech.json` | same folder | 0644 | `b0d09b9812be91c6ce0502e7d21f32e369d9d4da219c919ba57b7ba488884a78` |

- **Preflight:** live `lynx-speech` is `1cb110e2e53d...`; she is not speaking.
- **Install:** back up the four replaced files with `cp -p` to `/var/lib/noobia/backup/2026-12-17-letters/`; copy each file beside
  its target as `.new`, check the hash, set mode and owner root, `mv`. No restart: every call starts the programs afresh.
- **Verify:** hashes; `letters` with `list` answers `{"letters": []}`; one long spoken text is heard whole.
- **Rollback:** copy the backups back; remove the two new files. `letters.sqlite3` is hers and stays.

## Iris

`letters_db.py` to `/home/iris/noobia/autonomy/`, `letters.py` to `/var/lib/noobia/tools/`, and `iris_tools.py`,
`iris_tools.json` and `iris_say.json` with the limit at 20000 instead of 4000. Installed 2026-12-17 23:08 after her recorded
yes; backups in `/var/lib/noobia/packet-apply-letters-20261217/backups`.

**Follow-up, found while verifying:** her tool runner read at most 16 KiB of JSON, so a long letter (or 2700 Cyrillic
characters, escaped) was refused. `iris/mcp/agent_tool.py` now takes 256 KiB. Target
`/var/lib/noobia/iris/tool-runtime/agent_tool.py`, live `4e6814bd1ca9...`, owner and mode kept, SHA-256
`fcb12c30bf38bc94e447cf6c5de85c12b088d56f25f862d734e289d9a2e1d93e`. No restart. Rollback: the backup copy.

## Argus and the Noobs on Nexus

Nothing to install: `noobia-letters` on Nexus; on Argus's Pi, after his next pull, from `/noobia/argus`:
`python3 /noobia/repo/common/autonomy/letters_db.py list`.

## Rose

She has no live machine on this route yet. Her wrapper waits until Tom brings her tools up.
