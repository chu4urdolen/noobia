#!/usr/bin/env python3
"""S5 agent view: log a Noob's own actions to the ``noobia-agent`` view.

Linux-generic (PLACEMENT.md C7; moved from ``lynx/senses/agent/`` on 2026-12-21).
Lynx's installed copy at ``/usr/local/lib/noobia/senses/agent/lynx_agent_action_log.py``
keeps running unchanged until her own packet switches it.

This is NOT a sense. The contract (ARCHITECTURE §3, loop guard #1) is
that a Noob's own actions go to the ``noobia-agent`` view - never to
``noobia-sense`` - so the trigger can never be set off by its own
doing. This module is the single writer for that view:

- one bounded line per action: ``agent tool=<name> <detail>``
  (plain text, one line, at most 512 bytes);
- logged at ``user.info`` under the syslog ident ``noobia-agent``,
  which the view reader (``views.py``) finds by tag: in the journal on
  systemd hosts, in ``/var/log/messages`` (Lynx: ``/var/log/lynx/messages``)
  under BusyBox syslogd;
- no sense-line format, no NOOBIA prefix, no priority - on purpose.

The JSONL audit file stays the detailed record; the view carries the
human-readable trace.

    python3 agent_action.py battery_status "checked capacity"
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import syslog

IDENT = "noobia-agent"
LEVEL = syslog.LOG_INFO
MAX_LINE_BYTES = 512
TOOL_RE = re.compile(r"^[a-z0-9_]{1,48}$")


def action_line(tool: str, detail: str = "") -> str:
    """Build one bounded, single-line action record. Raises ValueError
    on a bad tool name or an over-long detail (no silent truncation of
    the tool name; detail is trimmed on byte boundaries)."""
    if not isinstance(tool, str) or not TOOL_RE.match(tool):
        raise ValueError(f"tool must match ^[a-z0-9_]{{1,48}}$, got {tool!r}")
    line = f"agent tool={tool}"
    if detail:
        line += " " + re.sub(r"\s+", " ", str(detail)).strip()
    raw = line.encode("utf-8")
    if len(raw) > MAX_LINE_BYTES:
        budget = MAX_LINE_BYTES
        cut = line[:budget]
        while len(cut.encode("utf-8")) > budget and cut:
            cut = cut[:-1]
        line = cut
    return line


def syslog_writer(ident: str, level: int, message: str) -> None:
    """The default writer: one bounded line to syslog under the
    given ident. Never raises for a missing daemon (BusyBox
    syslogd on Lynx, journald on Argus; on a test box without one the line is still returned by
    emit_action, which is the honest contract).

    Same rule as common/autonomy/viewlog.py (kept inline so this tool
    stays standalone): under unit tests, or with NOOBIA_VIEWS_SINK=null,
    nothing is written to the live view."""
    sink = os.environ.get("NOOBIA_VIEWS_SINK", "").strip().lower()
    if sink == "null" or (sink != "syslog" and "unittest" in sys.modules):
        return
    syslog.openlog(ident, 0, syslog.LOG_USER)
    syslog.syslog(level, message)
    syslog.closelog()


def emit_action(tool: str, detail: str = "", writer=None) -> str:
    """Log one action to the noobia-agent view. ``writer`` is
    injectable for tests; the default writes to syslog under the
    noobia-agent ident. Returns the line that was logged."""
    line = action_line(tool, detail)
    if writer is None:
        try:
            syslog_writer(IDENT, LEVEL, line)
        except Exception:
            pass  # no syslog available: the line is still reported
    else:
        writer(IDENT, LEVEL, line)
    return line


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Log one of this Noob's own actions to the noobia-agent view.")
    parser.add_argument("tool", help="the action name, e.g. battery_status")
    parser.add_argument("detail", nargs="*", help="short description words")
    args = parser.parse_args(argv)
    import json
    try:
        line = emit_action(args.tool, " ".join(args.detail))
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": "bad-action",
                          "detail": str(exc)[:200]}))
        return 1
    print(json.dumps({"ok": True, "ident": IDENT, "line": line}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
