#!/usr/bin/env python3
"""Run one Iris catalogue tool from Neo's shared agent ToolRegistry.

Installed next to iris_tools.py and iris_tools.json by the reviewed agent packet.
The generated manifest pairs are the only entry points offered to the agent.
"""

from __future__ import annotations

import json
import os
import re
import sys


MAX_INPUT = 256 * 1024        # 20000 characters, each escaped as JSON, fit with room to spare


def validate(schema: dict, args: object) -> dict:
    if not isinstance(args, dict):
        raise ValueError("arguments must be a JSON object")
    props = schema.get("properties", {})
    if schema.get("additionalProperties") is False and set(args) - set(props):
        raise ValueError("unknown argument")
    if set(schema.get("required", [])) - set(args):
        raise ValueError("missing required argument")
    for name, value in args.items():
        rule = props.get(name, {})
        kind = rule.get("type")
        if kind == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
            raise ValueError(f"{name} must be an integer")
        if kind == "string" and not isinstance(value, str):
            raise ValueError(f"{name} must be a string")
        if kind == "boolean" and not isinstance(value, bool):
            raise ValueError(f"{name} must be a boolean")
        if "enum" in rule and value not in rule["enum"]:
            raise ValueError(f"{name} must be one of: " + ", ".join(map(str, rule["enum"])))
        if kind == "integer":
            if value < rule.get("minimum", value) or value > rule.get("maximum", value):
                low, high = rule.get("minimum"), rule.get("maximum")
                allowed = (f"from {low} to {high}" if None not in (low, high) else
                           f"at least {low}" if high is None else f"at most {high}")
                raise ValueError(f"{name} must be {allowed}; you gave {value}")
        if kind == "string":
            if len(value) > rule.get("maxLength", 4000):
                raise ValueError(f"{name} is {len(value)} characters; the limit is {rule.get('maxLength', 4000)}")
            if "pattern" in rule and re.fullmatch(rule["pattern"], value) is None:
                raise ValueError(f"{name} does not match its format")
    return args


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1 or not re.fullmatch(r"iris_[a-z0-9_]+", argv[0]):
        print("expected one Iris tool name", file=sys.stderr)
        return 2
    # Neo owns the command path. A missing broker must fail rather than silently
    # switching the agent to Nexus's backup BLE route.
    os.environ["IRIS_TRANSPORT"] = "broker"
    # Keep the casebook on Neo even before the memory directory is created.
    # A test or a reviewed migration may explicitly override this location.
    os.environ.setdefault("IRIS_CASEBOOK", "/var/lib/noobia/memory/casebook.sqlite3")
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(raw) > MAX_INPUT:
            raise ValueError(f"tool arguments exceed {MAX_INPUT // 1024} KiB")
        args = json.loads(raw or b"{}")
        import iris_tools
        for spec, handler in iris_tools.load():
            if spec["name"] == argv[0]:
                result = handler(validate(spec["inputSchema"], args))
                print(result if isinstance(result, str) else json.dumps(result))
                return 0
        raise ValueError("unknown Iris tool")
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        print(f"Iris tool unavailable: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
