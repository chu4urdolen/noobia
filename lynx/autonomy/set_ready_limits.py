#!/usr/bin/env python3
"""Put Tom's limits (2026-12-08) into agent.worker.ready of a live noob.json; nothing else changes.

    set_ready_limits.py /etc/noobia/noob.json            # show old and new
    set_ready_limits.py /etc/noobia/noob.json --write    # replace the file atomically, same mode and owner
"""
import json
import os
from pathlib import Path
import sys

READY = {"command": ["/usr/local/bin/lynx-status"], "block_on_issues": False, "min_battery_percent": 15,
         "max_battery_temp_mC": 45000, "max_thermal_mC": 65000}


def main() -> int:
    path, write = Path(sys.argv[1]), sys.argv[2:] == ["--write"]
    before = path.stat()
    config = json.loads(path.read_text(encoding="utf-8"))
    worker = config["agent"]["worker"]
    print("old", json.dumps(worker["ready"]))
    worker["ready"] = dict(READY)
    print("new", json.dumps(worker["ready"]))
    if not write:
        return 0
    temporary = path.with_name(path.name + ".new")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        file.write(json.dumps(config, indent=2, ensure_ascii=False) + "\n")
        file.flush()
        os.fchown(file.fileno(), before.st_uid, before.st_gid)
        os.fchmod(file.fileno(), before.st_mode & 0o7777)
        os.fsync(file.fileno())
    os.replace(temporary, path)
    print("written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
