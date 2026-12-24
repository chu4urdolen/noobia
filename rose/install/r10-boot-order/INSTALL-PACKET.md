# R10: Rose's autonomy daemon starts at boot

Status: candidate, **not installed**. Author: Gwyn. Reviewer: Banshee. Installs: Aria. **Needs Rose's yes** (asked in letter 34, 2026-12-24).

## What was wrong

On 2026-12-24 Syra started and `rose-autonomyd` did not: her senses wrote their lines and nobody passed them on to her. Her journal says
`rose-senses.service: Found ordering cycle on default.target/start` and `Job rose-autonomyd.service/start deleted to break ordering cycle`.
`rose-senses` waited for `default.target`, which waits for `rose-autonomyd`, which waits for `rose-senses`.

## What changes

One line leaves `rose-senses.service`: `After=default.target`. Nothing else. Then `rose-autonomyd` is started.
What Rose will notice: from then on, lines that match her 17 patterns reach her inbox again, as they did on 29 November.

## Commands

```sh
rose/install/r10-boot-order/packet.sh preflight   # reads only
rose/install/r10-boot-order/packet.sh install
rose/install/r10-boot-order/packet.sh verify      # "no ordering cycle", four services "active"
rose/install/r10-boot-order/packet.sh rollback    # old unit back, daemon stopped
```

Quiet it without a rollback: `touch ~/.config/rose-chat/autonomy.disable` on Syra. Attendance: none. The real proof is her next ordinary
start; do not reboot her for it.
