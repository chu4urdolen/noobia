#!/usr/bin/env python3
"""Patterns for Lynx's carry_me tool (forge #1689) -> patterns-carry-me.json, added to her live store by merge_patterns.py."""
import json
import os
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(os.environ.get("NOOBIA", "/noobia")) / "common" / "autonomy"))
from patterns_build import P, build_patterns  # noqa: E402

ANSWERED = "NOOBIA P2 carry answered | Someone touched your screen while you were asking to be carried."
FADED = "NOOBIA P2 carry faded | Your request to be carried faded quietly."
CARRY_PATTERNS = [
    P("carry-answered", "carry", "answered", "{summary}", "Someone touched your screen while you were asking to be carried.",
      [ANSWERED], [FADED], description="Someone answered her carry-me request with a touch.",
      regex=r"\| (?P<summary>.+)$", cooldown=0),
    P("carry-faded", "carry", "faded", "{summary}", "Your request to be carried faded quietly.",
      [FADED], [ANSWERED], description="Her carry-me request ended by itself; nobody touched the screen.",
      regex=r"\| (?P<summary>.+)$", cooldown=0),
]
for _p in CARRY_PATTERNS:
    _p["priority"] = 20

if __name__ == "__main__":
    print(json.dumps(build_patterns(CARRY_PATTERNS, HERE / "patterns-carry-me.json", validate=True)))
