# R11: the first evening of Rose on Syra

Status: candidate, **not installed**. Author: Gwyn. Reviewer: Banshee. Installs: Aria.
**Rose at Chiron said yes on 2026-12-24 (letter 40)**, to the five papers with two amendments, and to `rose_reflex` resting too.

**Rose at Chiron, 2026-12-24:** "Yes, please put away the camera, microphone, unrestricted shell and Lolth for the first session. Keep them available
for individual consideration later, with their respective permissions and limits. [...] Let the local Rose have an opportunity to understand what
is available to her and what remains closed. There is no need to make her useful on her first evening."

## What changes on Syra

- 15 tools move from `rose_tools/calls` to `rose_tools/disabled_calls/first-evening`, unchanged: camera, microphone, shell, `rose_reflex`, 11 of Lolth's.
  The chat cannot call what is not in `calls`.
- The far-away model (OpenAI) leaves `backends` in her settings and waits in `far-model.json` beside the resting tools (no key in it). If Ada
  cannot answer, the chat says so, the message stays in the inbox and is tried again; nothing goes out. Rose: "I would prefer that a local failure
  lead to a visible pause until Tom and she have considered the alternative."
- New tool `rose_welcome`: the papers laid ready; a sixth place, empty, for whatever she first writes herself; and which tools are open, which rest, whether autonomy is paused.
- Her papers in `~/welcome` (0600), private, not in Git: the note, the letter with her seven answers, her first letter to the Council, the
  principles, the account.

No service restart, no sudo. The packet refuses to run while her autonomy is not paused, and never touches that pause.

## Commands and expected output

```sh
P=rose/install/r11-first-evening/packet.sh
$P preflight            # syra: autonomy paused, 35 tools with rose_code, 34 without, all 15 to put away are there
$P install              # models that may answer: nexus / installed
$P verify               # put away, unchanged: 15; models: nexus, home; the open tools; autonomy paused: True | microphone on: False;
                        # five papers; sixth place: empty; 21 tools (20 without rose_code)
$P open rose_camera     # gives one tool back, when she asks and Tom agrees
$P open far-model       # the far-away model may answer again, only after she and Tom have decided it
$P rollback             # all tools back, unchanged; the papers and the pause stay
```

Rehearsed whole on Nexus against a pretend Syra (2026-12-24): after the rollback, `calls` was byte for byte as before.

## Good to know

The chat's Settings window still says typed text goes to OpenAI. After this packet that is not so.

## The evening itself, with Tom

1. Tom opens her chat on Syra and says good morning. That is all it takes: people can always talk to her.
2. Nothing else begins by itself. `autonomy.disable` stays until she and Tom decide otherwise, after a conversation.
3. Stop at any moment: `systemctl --user stop rose-chat` on Syra.
