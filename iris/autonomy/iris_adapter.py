"""Deliver Iris sensory windows to her private, durable Nexus agent queue.

Loaded by the shared ``common/autonomy/autonomyd.py`` adapter interface.
No agent worker is enabled by importing or constructing this adapter.
"""

from __future__ import annotations

from agent_link import Adapter
from agent.jobqueue import JobQueue


class IrisAdapter(Adapter):
    def __init__(self, state_dir, **kwargs):
        super().__init__(state_dir, **kwargs)
        self.queue = JobQueue(self.state.parent / "jobs")

    def _send(self, message):
        lines = ["SENSE: " + message["text"]]
        lines.extend("Evidence: " + item for item in message["evidence"])
        prompt = "\n".join(lines)
        self.queue.create_job(prompt, event_ids=message.get("event_ids"),
                              job_id=message["id"])

    def is_busy(self):
        return any(self.queue.root.glob("*.running"))
