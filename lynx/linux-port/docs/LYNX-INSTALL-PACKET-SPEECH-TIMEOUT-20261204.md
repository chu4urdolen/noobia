# Install packet LNX-SPEECH-TO: speech tools may talk longer than 15 s

Author: Gwyn, 2026-12-04. Reviewer: Dushich. Installer: Aria. Attendance: none.

## Why
Tom heard Lynx say a line twice (about 15:01). Her answer was 376 characters,
roughly 25 s of speech. `lynx-speech` plays each sentence before it returns,
but `lynx_speak`, `speak` and `lynx_speech` each had `"timeout": 15`. The tool
registry killed the call mid-speech and reported `ok:false` (audit log:
`lynx_speak` false, then `lynx_speech` false). She retried with another speech
tool. `lynx-speech` appends the line to her thought file before it speaks, so
the line also appears twice in `lynx_thought.txt`. The voice service on Nexus
was healthy, and the power mode stayed `active`.

## Change
`"timeout": 15` becomes `60` in three tool descriptions. The registry's ceiling
is 65 s. Nothing else changes.

| Source | Lynx target | Owner, mode | SHA-256 new | Installed now (expected) |
| --- | --- | --- | --- | --- |
| `lynx/tools/local_calls/lynx_speak.json` | `/usr/local/share/lynx/agent-tools/lynx_speak.json` | root:root 644 | `9ada73858620...` | `405c398498e2...` |
| `lynx/tools/local_calls/speak.json` | `/usr/local/share/lynx/agent-tools/speak.json` | root:root 644 | `f3380bb544aa...` | `3ac16bbe8b05...` |
| `lynx/tools/local_calls/lynx_speech.json` | `/usr/local/share/lynx/agent-tools/lynx_speech.json` | root:root 644 | `26ad563b96fe...` | `24242878e287...` |

Full hashes: `sha256sum lynx/tools/local_calls/{lynx_speak,speak,lynx_speech}.json`
at the packet's commit.

## Install
```sh
D=/usr/local/share/lynx/agent-tools; S=bak-gwyn-speechto-20261204
sha256sum $D/lynx_speak.json $D/speak.json $D/lynx_speech.json      # preflight: the "installed now" hashes
for n in lynx_speak speak lynx_speech; do cp -p $D/$n.json $D/$n.json.$S; install -o root -g root -m 644 /tmp/lnx-speech/$n.json $D/$n.json; done
sha256sum $D/lynx_speak.json $D/speak.json $D/lynx_speech.json      # the new hashes
```
The registry reads the tool descriptions when the worker builds its catalog. If
the catalog is cached, restart `lynx-agent-worker` while no job is running.

## Verify
Her next long line is spoken once. `/var/log/lynx-agent.jsonl` shows the speech
tool with `"ok":true`, and the line appears once in `lynx_thought.txt`.

## Rollback
`for n in lynx_speak speak lynx_speech; do cp -p $D/$n.json.$S $D/$n.json; done`
