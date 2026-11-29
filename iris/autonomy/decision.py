"""Parse Iris's optional bounded action choice from an inference reply."""

from __future__ import annotations

import json

from actions import command_for


def parse_decision(text: str, *, allow_action: bool = True) -> tuple[str, dict | None]:
    """Plain prose remains a valid reply; malformed actions become no action."""
    try:
        item = json.loads(text)
    except (TypeError, ValueError):
        return str(text).strip(), None
    if not isinstance(item, dict) or not isinstance(item.get("response"), str):
        return str(text).strip(), None
    response = item["response"].strip()
    if not response:
        return "", None
    action = item.get("action")
    if not allow_action or not isinstance(action, dict):
        return response, None
    name, args = action.get("name"), action.get("args")
    if not isinstance(name, str) or not isinstance(args, dict):
        return response, None
    try:
        command_for(name, args)
    except ValueError:
        return response, None
    return response, {"name": name, "args": args}
