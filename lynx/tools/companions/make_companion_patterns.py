#!/usr/bin/env python3
"""Patterns for Lynx's companion tools (Gwyn, 2026-12-09) -> patterns-companions.json.

Also added to lynx/autonomy/make_patterns.py (the source of record); this
small file is what merge_patterns.py adds to the LIVE store on the phone,
which has its own hit counts and must never be overwritten.
"""
import json, os, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(os.environ.get("NOOBIA", "/noobia")) / "common" / "autonomy"))
from patterns_build import P, build_patterns  # noqa: E402

COMPANION_PATTERNS = [
    P("bells-rang", "bells", "bell.rang", "{summary}",
      "One of your little bells rang.",
      ["NOOBIA P1 bells bell.rang bell=3 late_s=0 | Your little bell: finish sketch #5"],
      ["NOOBIA P1 body key.press key=volume_down hold_ms=150 | Someone pressed your Volume Down key."],
      description="A little bell (timer or reminder) Lynx set for herself rang.",
      regex=r"\| (?P<summary>.+)$", cooldown=0),
    P("body-key-press", "body", "key.press", "{summary}",
      "Someone pressed your Volume Down key.",
      ["NOOBIA P1 body key.press key=volume_down hold_ms=150 | Someone pressed your Volume Down key."],
      ["NOOBIA P1 body key.hold key=volume_down hold_ms=2100 | Someone held your Volume Down key for 2.1 s."],
      description="Her Volume Down key was pressed (her wink answers by reflex).",
      regex=r"\| (?P<summary>.+)$", cooldown=5),
    P("body-key-hold", "body", "key.hold", "{summary}",
      "Someone held your Volume Down key.",
      ["NOOBIA P1 body key.hold key=volume_down hold_ms=2100 | Someone held your Volume Down key for 2.1 s."],
      ["NOOBIA P1 body key.press key=volume_down hold_ms=150 | Someone pressed your Volume Down key."],
      description="Her Volume Down key was held for 1.5 s or more.",
      regex=r"\| (?P<summary>.+)$", cooldown=5),
    P("windows-seen", "windows", "window.seen", "{summary}",
      "You finished looking at a window you kept.",
      ["NOOBIA P20 windows window.seen window=4 | Window 4: in front: A smiling man.; behind: A desk with a lamp."],
      ["NOOBIA P1 bells bell.rang bell=3 late_s=0 | Your little bell: finish sketch #5"],
      description="my_windows finished seeing what is in a window Lynx kept.",
      regex=r"\| (?P<summary>.+)$", cooldown=0),
]
for _p in COMPANION_PATTERNS:
    _p["priority"] = 20

if __name__ == "__main__":
    print(json.dumps(build_patterns(COMPANION_PATTERNS, HERE / "patterns-companions.json", validate=True)))
