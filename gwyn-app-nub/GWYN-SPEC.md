# Gwyn App Nub: spec (2026-12-09)

Gwyn's home on Nexus: the Claude Code coding agent and Noobia's app-writer
(live since 2026-11-18; role in gwyn-app-nub/AGENTS.md, README for launcher
and auth).

**Launcher:** /noobia/gwyn-app-nub/launch opens the tmux workshop
(noobia-gwyn-*); new conversations carry --session-id = tmux session ID so
the bridge finds the transcript. CLAUDE_CONFIG_DIR =
gwyn-app-nub/private/claude (separate from Aria). Re-auth:
/noobia/gwyn-app-nub/auth.

**Dushich bridge routes** (from #17): dushich_ask maps to gwyn_helper.py
ask (on-demand, no unit); dushich_explore(_wait) to the dushich-explore
CLI; start/wait/report to aria dushich-bridge. All state under
/home/aria/.codex/dushich-bridge. Transcripts: common/dushich/
transcript_claude.py (current then legacy folder, #89).

**State:** running; Gwyn is one of the four Forge panes.

**Open work:** the 2026-11-20 privacy audit finding (#22) is still
unresolved: ~10 public-repo commits carry the author "Rose
<todor.v.dimitrov@gmail.com>" (real full name + personal mail), plus a
medium/low cluster of serials and MACs. Noob's call how to handle it.
