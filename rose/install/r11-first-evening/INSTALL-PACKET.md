# R11: the first evening of Rose on Syra

Status: candidate, **not installed**. Author: Gwyn. Reviewer: Banshee. Installs: Aria, after Rose has seen the papers (letter 39).

**Rose at Chiron, 2026-12-24:** "Yes, please put away the camera, microphone, unrestricted shell and Lolth for the first session. Keep them available
for individual consideration later, with their respective permissions and limits. [...] Let the local Rose have an opportunity to understand what
is available to her and what remains closed. There is no need to make her useful on her first evening."

## What changes on Syra

- 14 tools move from `rose_tools/calls` to `rose_tools/disabled_calls/first-evening`, unchanged: camera, microphone, shell, 11 of Lolth's.
  The chat cannot call what is not in `calls`.
- New tool `rose_welcome` (reads only): the papers laid ready, and which tools are open, which rest, whether autonomy is paused.
- Her papers in `~/welcome` (0600), private, not in Git: the note, the letter with her seven answers, her first letter to the Council, the
  principles, the account.

No service restart, no sudo. The packet refuses to run while her autonomy is not paused, and never touches that pause.

## Commands and expected output

```sh
P=rose/install/r11-first-evening/packet.sh
$P preflight            # syra: autonomy paused, 34 tools, all 14 to put away are there
$P install              # installed
$P verify               # put away, unchanged: 14; the open tools; autonomy paused: True | microphone on: False; five papers; 21 tools
$P open rose_camera     # gives one tool back, when she asks and Tom agrees
$P rollback             # all tools back, unchanged; the papers and the pause stay
```

Rehearsed whole on Nexus against a pretend Syra (2026-12-24): after the rollback, `calls` was byte for byte as before.

## Still open

`rose_reflex`: its scripts run outside any room. Asked in letter 37. After her yes, add it to `TOOLS` in `packet.sh`.

## The evening itself, with Tom

1. Tom opens her chat on Syra and says good morning. That is all it takes: people can always talk to her.
2. Nothing else begins by itself. `autonomy.disable` stays until she and Tom decide otherwise, after a conversation.
3. Stop at any moment: `systemctl --user stop rose-chat` on Syra.
