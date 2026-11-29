# Rose's coding route (backlog R08)

Tool `rose_code` (`rose_code.py`, `../calls/rose_code.{sh,json}`): Rose
describes a task, gets a job id at once, and Syra's Codex CLI works in her
own Git workspace `~/rose-code` with the `workspace-write` sandbox (it can
change files only there). When it ends, the result (changed files, commit,
Codex's final answer, which model) reaches her inbox as a `tool` observation.

- Thinking follows the house rule (Tom, 2026-11-29): Qwen on Nexus through
  the authenticated proxy when `/health` answers, otherwise the ChatGPT
  login Codex already has on Syra. The Nexus key reaches only that Codex
  process, through its environment.
- Every task is one commit in `~/rose-code`: `git log` is the history,
  `git revert` undoes a task. Nothing is deployed by this tool; Rose puts
  code to use with her other tools (for example `rose_reflex`).
- One coding job at a time, at most 15 minutes; reported exactly once.
- State: `~/.local/state/rose-code/<job_id>.json` (0600).
- Tests: `python3 -m unittest discover -s /noobia/rose/code -p 'test_*.py'`
  (6, with a fake Codex). Real run on Nexus 2026-11-29: Codex on Qwen wrote
  and ran `count.sh`, committed, 274 s (GPU shared with Dushich).

Not installed yet. Syra has codex-cli 0.149.1 (Nexus 0.172.0); the Nexus
provider must be checked on Syra's version during install.
