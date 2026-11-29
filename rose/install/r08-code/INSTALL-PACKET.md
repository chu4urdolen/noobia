# R08-code: Rose's coding route

Status: candidate, **not installed**. Author: Gwyn. Reviewer: Dushich.
After the R05–R08 bundle (preflight checks `rose-reflexd` is running).
Tom, 2026-11-29: coding follows the house rule, Nexus first, then tokens.

Ships commit **`153890e`** via `git archive`: [`FILES`](FILES),
[`MANIFEST.sha256`](MANIFEST.sha256).

## What changes

- Tool `rose_code` (35th): Codex in Rose's workspace `~/rose-code` with the
  `workspace-write` sandbox, on Qwen through Nexus when Nexus answers, else
  her ChatGPT login; one job at a time, 15 minutes; every task committed;
  the result returns as an observation ([code README](../../code/README.md)).
- `agent.md`: one paragraph of environment facts about `rose_code`
  (replaces the bundle's version, hash in [`OLD.sha256`](OLD.sha256)).
- No service restart: the chatbot reads tools and `agent.md` every turn.

Checked on Syra 2026-11-29 (before this packet): codex-cli 0.149.1 with the
Nexus provider and `workspace-write` created a file on Qwen, exit 0.

## Commands

```sh
rose/install/r08-code/packet.sh preflight   # 2026-11-29: stops correctly, "install the R05-R08 bundle first"
rose/install/r08-code/packet.sh install     # stage, hash-check, staged tests on Syra, back up agent.md, place files
rose/install/r08-code/packet.sh verify      # installed hashes, rose_code list, tools: 35
rose/install/r08-code/packet.sh rollback    # restore agent.md, remove the tool and code dir
```

## Expected output

install: `staged: hashes match`, `staged tests: code OK`, `rose_code.sh`,
`installed`. verify: `installed files match`, `{"ok": true, "jobs": []}`,
`tools: 35`.

## Disable and rollback

`packet.sh rollback`. Rose's workspace `~/rose-code` and job records stay.

## Attendance

None. Nothing runs until Rose starts a coding job herself.

## Reviews

| Reviewer | Date | Verdict |
|---|---|---|
| Dushich | | |
