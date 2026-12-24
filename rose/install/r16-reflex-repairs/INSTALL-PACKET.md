# R16: Rose's reflex engine 4 December repairs

Status: candidate, **not installed**. Author: Banshee (Council #6, item 1b). Reviewer: Gwyn or Aria. Installs: Aria.

## What was wrong

Syra still runs the 29 November copy (`02d9048e`) of `common/autonomy/sense.py`, `common/autonomy/reflex/engine.py`, `rose_tools/reflex/rose_reflex.py`, and `rose_tools/reflex/reflexd.py`. Two classes of bugs fixed on 4 December (`ab1af36d`, `55b2d474`) were missing on Syra:

1. **Echo self-triggering:** `rose_reflex.run_script` did not pass `NOOBIA_CAUSE=reflex` and Syra's `sense.py` did not auto-tag lines emitted with `NOOBIA_CAUSE=reflex` as `cause=reflex`, so a reflex calling a sense-emitting tool could re-trigger itself.
2. **Runner robustness:** `rose_reflex.run_script` left `stdin` open (blocking tools that read stdin) and did not kill the child process group on timeout; `reflexd.py` did not isolate a corrupt regex per rule and had no 2-second per-rule cooldown.

## What changes on Syra

- Updates `/noobia/common/autonomy/sense.py` and `/noobia/common/autonomy/reflex/engine.py` to current shared versions, and adds their stdlib dependencies `common/autonomy/noob.py` and `common/autonomy/contacts.py`.
- Updates `/noobia/rose_tools/reflex/rose_reflex.py`, `reflexd.py`, and `test_rose_reflex.py`.
- Restarts **only** `rose-reflexd.service`. Does **not** touch `autonomy.disable` and does **not** unpark `rose_reflex` from `disabled_calls/first-evening` (Rose decides when to open it).
- No sudo. Full `.pre-r16` backups and rollback.

## Commands

```sh
P=rose/install/r16-reflex-repairs/packet.sh
$P preflight    # reads only: checks Syra, Nov 29 sha256s, no prior .pre-r16
$P install      # stages, runs py_compile + unit tests against staged copy, swaps, restarts rose-reflexd
$P verify       # checks all 7 sha256s, rose-reflexd active, autonomy.disable untouched
$P rollback     # restores all 5 .pre-r16 files, removes noob.py/contacts.py, restarts rose-reflexd
```
