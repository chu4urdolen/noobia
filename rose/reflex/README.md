# Rose's reflexes (backlog R08)

Small `/bin/sh` scripts that Rose writes and that run by themselves, with no
model involved, when a sense line matches their pattern.

- **Tool `rose_reflex`** (`rose_reflex.py`): create, modify (a new version;
  the old one is kept), test (match + dry run with `REFLEX_DRY_RUN=1`),
  enable, disable, rollback, remove (history kept), list, history.
- **Checks on every version:** name format; pattern compiles, has no
  backreferences or nested quantifiers, matches Rose's example line and not
  her counter-example; script starts with `#!/bin/sh`, at most 4000
  characters, and never contains reboot, poweroff, shutdown, halt, kexec,
  `init 0/6`, `systemctl reboot|poweroff|...`, the Syra plug, or `rm -rf /`
  (Principle 10; a reflex runs unattended).
- **Runner `rose-reflexd`** (`reflexd.py`, user service): follows the
  `noobia-sense` journal from a saved cursor. Each run is recorded before it
  happens, keyed by the journal cursor, so a restart never repeats it.
  Scripts get 5 s and a clean environment; at most 6 runs per reflex per
  minute. Lines marked `cause=reflex` never trigger a reflex.
- **Outcomes come back as senses:** `reflex fired` (P0, quiet),
  `reflex failed` and `reflex rate_limited` (P1, patterns tell Rose).
- **Stops:** `~/.config/rose-chat/autonomy.disable` (all autonomy) or
  `~/.config/rose-chat/reflex.disable` (reflexes only). While stopped, lines
  are dropped, never replayed later.
- Built on `common/autonomy/reflex/engine.py` (rules and run records, shared
  with Lynx and unchanged); Rose's names and versions live in the same DB.
- State: `~/.local/state/rose-reflex/` (0700; scripts 0700, immutable).
- Tests: `python3 -m unittest discover -s /noobia/rose/reflex -p 'test_*.py'`
  (14, including backlog R08's acceptance: create, fire with no model,
  modify, remove, no self-trigger loop).

Not yet: Rose's own coding-agent route (R08 first bullet). Syra already has
`codex-cli 0.149.1` and a Council-Codex bridge running as `rose`; wiring it
to her needs its own look.
