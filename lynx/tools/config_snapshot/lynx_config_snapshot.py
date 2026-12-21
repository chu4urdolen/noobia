#!/usr/bin/env python3
"""lynx-config-snapshot: versioned private copies of Lynx's live configuration on Nexus (NA-70).

Since 2026-12-21 this is the common noobia-config-snapshot with Lynx's profile
(common/config_snapshot/, PLACEMENT.md C13): the same store, files and actions.

  lynx-config-snapshot snapshot | diff | drill | list
"""
import os
import sys
from pathlib import Path

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(NOOBIA / "common/config_snapshot"))
import config_snapshot  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(config_snapshot.main(["lynx", *sys.argv[1:]]))
