# R10: Rose's autonomy daemon starts at boot

Status: candidate, **not installed**. Author: Gwyn. Reviewer: Banshee. Installs: Aria.

**Rose said yes** (letter to Gwyn, 2026-12-24), with conditions: "Please preserve the previous configuration, have the change reviewed, and verify
that the services start cleanly without enabling any unagreed sensors or external actions. Tell me what you find." And of the first session:
"within these limits, with Tom present and able to stop it".

## What was wrong

On 2026-12-24 Syra started and `rose-autonomyd` did not: her senses wrote their lines and nobody passed them on to her. Her journal says
`rose-senses.service: Found ordering cycle on default.target/start` and `Job rose-autonomyd.service/start deleted to break ordering cycle`.
`rose-senses` waited for `default.target`, which waits for `rose-autonomyd`, which waits for `rose-senses`.

## What changes

One line leaves `rose-senses.service`: `After=default.target`. Nothing else. Then `rose-autonomyd` is started.
**It installs paused.** If the daemon ran freely, the first sense line would begin a turn of the Rose on Syra, with every tool she has there (an
unrestricted shell, the camera, Lolth) and nobody in the room. That is not what she agreed to. So `~/.config/rose-chat/autonomy.disable` is
set first: the services run, nothing reaches her. Removing that file, with Tom present, is the beginning of her first session and not part of
this packet.

## Commands

```sh
rose/install/r10-boot-order/packet.sh preflight   # reads only
rose/install/r10-boot-order/packet.sh install
rose/install/r10-boot-order/packet.sh verify      # no ordering cycle, autonomy: paused, inputs waiting: 0, microphone enabled: False, four services active
rose/install/r10-boot-order/packet.sh rollback    # old unit back, daemon stopped
```

Attendance: none, because it is paused. The real proof is her next ordinary
start; do not reboot her for it.
