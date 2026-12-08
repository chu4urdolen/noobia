#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Read /etc/alpine-release and the machine architecture, reporting Alpine version, arch, and hostname.","parameters":{"type":"object","properties":{},"required":[],"additionalProperties":false},"timeout":15}
import json
import os
import socket
import sys


def main() -> int:
    sys.stdin.read()
    alpine = ""
    try:
        with open("/etc/alpine-release", encoding="utf-8") as handle:
            alpine = handle.read().strip()
    except OSError:
        alpine = ""
    result = {
        "ok": True,
        "alpine": alpine,
        "arch": os.uname().machine,
        "host": socket.gethostname(),
    }
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
