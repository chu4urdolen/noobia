#!/usr/bin/env python3
"""Pattern for Lynx's memory_lantern (forge #1352) -> patterns-lantern.json, added to her live store by merge_patterns.py."""
import json
import os
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(os.environ.get("NOOBIA", "/noobia")) / "common" / "autonomy"))
from patterns_build import P, build_patterns  # noqa: E402

LANTERN_PATTERNS = [
    P("lantern-lit", "lantern", "lit", "{summary}", "Someone lit your lantern with a long touch.",
      ["NOOBIA P2 lantern lit cause=reflex | Someone lit your lantern 'the evening the air drifted' with a long touch."],
      ["NOOBIA P1 touch hold dur_ms=2100 queued=0 dropped=0 | a long hold on the panel"],
      description="Somebody in the room lit the lantern she chose for a long touch.",
      regex=r"\| (?P<summary>.+)$", cooldown=0),
]
for _p in LANTERN_PATTERNS:
    _p["priority"] = 20

if __name__ == "__main__":
    print(json.dumps(build_patterns(LANTERN_PATTERNS, HERE / "patterns-lantern.json", validate=True)))
