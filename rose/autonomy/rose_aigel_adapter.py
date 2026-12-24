"""RoseAdapter: shared autonomy harness -> Rose's durable inbox (R03).

The shared ``autonomyd`` (``common/autonomy``) reads Rose's sense lines,
chunks them, matches patterns or asks Aigel, and hands each observation to
this adapter. ``_send`` commits it to the same SQLite inbox the chatbot's
single agent reads (``rose/chatbot/inbox.py``), as kind ``sense``.

So "delivered" here means durably stored for Rose, and the inbox separately
records when her agent has actually processed it (``acked``). The base class
supplies validation, the kill switch, idempotent ids and the rate limit.

Config name (``common/autonomy/config/rose.json``):
``"spec": "rose_aigel_adapter:RoseAdapter"``.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys

NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
for extra in (NOOBIA / 'common/autonomy', NOOBIA / 'rose/chatbot',
              NOOBIA / 'rose_tools/chatbot'):          # Syra's compatibility layout
    if extra.is_dir() and str(extra) not in sys.path:
        sys.path.append(str(extra))

import agent_link  # noqa: E402
from inbox import DEFAULT_PATH, Inbox  # noqa: E402

MAX_ITEM_CHARS = 8000


def render(message):
    """Observation text plus its evidence and ids, as one inbox item."""
    lines = [message['text']]
    if message.get('evidence'):
        lines.append('Evidence:')
        lines.extend('  ' + line for line in message['evidence'])
    ids = message.get('event_ids') or []
    lines.append(f"(message {message['id']}, pattern {message.get('pattern_id') or 'none'}"
                 + (f", events {' '.join(ids[:20])}" if ids else '') + ')')
    return '\n'.join(lines)[:MAX_ITEM_CHARS]


class RoseAdapter(agent_link.Adapter):
    def __init__(self, state_dir, *, inbox_path=None, **kw):
        super().__init__(state_dir, **kw)
        self.inbox = Inbox(inbox_path or DEFAULT_PATH, recover=False)
        self.own_rest = self.kill_switch.with_name('autonomy.rest')      # her own stop, beside everybody else's

    def deliver(self, message):
        if self.own_rest.exists():
            return self._receipt('disabled', message.get('id') if isinstance(message, dict) else None, str(self.own_rest))
        return super().deliver(message)

    def _send(self, message):
        kind = 'diagnostic' if message.get('kind') == 'diagnostic' else 'sense'
        source = str(message.get('source') or 'autonomy')[:40]
        # Raises InboxFull rather than dropping; the base class then reports
        # "failed" and keeps the id unrecorded, so the harness can retry.
        self.inbox.put(render(message), source, kind=kind)
