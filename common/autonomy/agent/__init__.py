"""Common autonomy agent subsystem for all Noobs (NA-81, NA-82, HARNESS.md H4).

- agent.py: the one Noob agent (SENSE and CHAT turns), configured by noob.json.
- JobQueue: durable filesystem queue with HMAC verification.
- ToolBroker: privileged isolation daemon validating tools and arguments.
- Injection: prompt injection inspection and message sanitization.

Names are imported on first use, so a Noob that ships only agent.py (Lynx)
can import ``autonomy.agent.agent`` without the rest of the package.
"""

from importlib import import_module

_WHERE = {
    "JobQueue": "jobqueue", "QueueError": "jobqueue",
    "scrub": "injection", "inspect": "injection", "check_message": "injection",
    "ToolBroker": "broker", "manifest": "broker", "validate_args": "broker", "dispatch_tool": "broker",
    "agent_health": "health", "ask_coder": "coder_tool",
}
__all__ = sorted(_WHERE)


def __getattr__(name):
    if name in _WHERE:
        return getattr(import_module(f".{_WHERE[name]}", __name__), name)
    raise AttributeError(name)
