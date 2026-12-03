# noobia-quota: token limits of the cloud Noobs

`noobia-quota` (MCP `token_quota`) shows, for Aria, Banshee, and Gwyn, the remaining % of the
5-hour and weekly windows and how long until each resets, plus advice when a window runs low
(wait if the reset is near, else hand off). Dushich, Lynx, and Aigel run on local Qwen: no limit.

| Noob | Source (the provider's own figure) |
| --- | --- |
| Gwyn (Claude Code) | Anthropic's usage endpoint with Gwyn's login (what `/usage` shows) |
| Aria (Codex) | `rate_limits` Codex writes into her newest rollout each turn (primary = 5-hour, secondary = weekly); a window past its reset counts as full |
| Banshee (Antigravity) | `agy -p /usage` (no model turn); her Gemini models first |

Cache: `~/.local/state/noobia/quota.json` (60 s), refreshed every minute by `noobia-forge-presence`.

**Every prompt** carries the Noob's own line, `[noobia-quota] ...`:

- Gwyn: `UserPromptSubmit` hook in `gwyn-app-nub/private/claude/settings.json`.
- Aria: `~/.codex/hooks.json`, trusted by `[hooks.state."/home/aria/.codex/hooks.json:user_prompt_submit:0:0"]`
  in `~/.codex/config.toml`. Codex runs only hooks someone trusted; the hash covers the hook
  definition (not its path), so a changed hook must be trusted again (Codex asks at start).
- Banshee: named hook `noobia-quota` (`PreInvocation`, injected once per turn) in `~/.gemini/config/hooks.json`.

Also shown on the Forge window's badge and the wall's token panel. Tests: `python3 -m unittest discover -s common/quota`.
