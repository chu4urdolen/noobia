#!/usr/bin/env python3
"""Lynx's security journal for Argus (LNX-91), called by her senses loop every 30 s.

The work is in the common share_lines.py; her terms are in share-with-argus.json beside this
file (lynx/linux-port/docs/LYNX-SECURITY-TO-ARGUS.md). Lynx can stop it at any time:
  touch /etc/lynx/share-with-argus.disable
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import time

HERE = Path(__file__).resolve().parent
OFF = Path("/etc/lynx/share-with-argus.disable")
_loaded: dict = {}


def share_lines():
    if "module" not in _loaded:
        for path in (HERE / "share_lines.py",
                     Path(os.environ.get("NOOBIA", "/noobia")) / "common/autonomy/senses/share_lines.py"):
            if path.is_file():
                spec = importlib.util.spec_from_file_location("noobia_share_lines", path)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                _loaded.update(module=module, talk=module.outbox())
                break
        else:
            raise RuntimeError("share_lines.py was not found")
    return _loaded["module"], _loaded["talk"]


def run() -> tuple[dict, int]:
    if OFF.exists():
        return {"ok": True, "sense": "share", "result": "off, by Lynx's switch"}, 0
    module, talk = share_lines()
    config = json.loads((HERE / "share-with-argus.json").read_text(encoding="utf-8"))
    boot = Path("/proc/sys/kernel/random/boot_id").read_text()[:8]
    result = module.run(config, talk, time.time(), boot)
    return {"sense": "share", **result}, 0 if result.get("ok") else 1


if __name__ == "__main__":
    answer, code = run()
    print(json.dumps(answer, ensure_ascii=False))
    raise SystemExit(code)
