#!/usr/bin/env python3
"""Keep the Hue bridge's address right in our configuration files, wherever the router moves the bridge.

    hue_find.py CONF [CONF ...]            check, and correct HUE_BRIDGE_IP when the bridge has moved
    hue_find.py CONF --learn ADDRESS       remember the bridge at ADDRESS as ours (once)

The bridge is recognised by its own identity (HUE_BRIDGE_ID in the file), never by its address. Asking for it needs no key, and the key is
never sent by this program. Only the standard library; looks only in the local /24, and only when the known address does not answer.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import urllib.request


def bridge_at(address, timeout=1.5):
    """The identity of the Hue bridge at this address, or None."""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://{address}/api/config", timeout=timeout) as answer:
            found = json.loads(answer.read(20000)).get("bridgeid")
            return found.upper() if isinstance(found, str) else None
    except (OSError, ValueError, AttributeError):
        return None


def read(path):
    rows = (line.split("=", 1) for line in path.read_text().splitlines() if "=" in line and not line.lstrip().startswith("#"))
    return {key.strip(): value.strip() for key, value in rows}


def write(path, **new):
    """Change only these keys, keep every other line, replace the file in one step with its old mode."""
    lines, left = [], dict(new)
    for line in path.read_text().splitlines():
        key = line.split("=", 1)[0].strip()
        lines.append(f"{key}={left.pop(key)}" if key in left else line)
    lines += [f"{key}={value}" for key, value in left.items()]
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".hue-")
    with os.fdopen(fd, "w") as out:
        os.fchmod(fd, path.stat().st_mode & 0o777)
        out.write("\n".join(lines) + "\n")
        out.flush()
        os.fsync(fd)
    os.replace(name, path)


def neighbours(near):
    """Every address in the /24 where the bridge was; if this machine is not on that network, in the /24 of each network it is on."""
    rows = json.loads(subprocess.run(["ip", "-j", "-4", "addr"], capture_output=True, text=True, timeout=5).stdout)
    nets = {ipaddress.ip_network(f"{a['local']}/24", strict=False) for r in rows for a in r.get("addr_info", []) if a.get("scope") == "global"}
    try:
        nets = {net for net in nets if ipaddress.ip_address(near) in net} or nets
    except ValueError:
        pass
    return [str(host) for net in sorted(nets) for host in net.hosts()]


def find(identity, addresses):
    with ThreadPoolExecutor(64) as pool:
        for address, found in zip(addresses, pool.map(bridge_at, addresses)):
            if found == identity:
                return address
    return None


def check(paths, look=bridge_at, search=None):
    """One line for every file; 0 when all of them point at the bridge."""
    search = search or (lambda identity, near: find(identity, neighbours(near)))
    where, worst = {}, 0
    for path in paths:
        conf = read(path)
        identity, address = conf.get("HUE_BRIDGE_ID", "").upper(), conf.get("HUE_BRIDGE_IP", "")
        if not identity:
            print(f"{path}: no HUE_BRIDGE_ID yet; run --learn once")
            worst = 1
        elif look(address) == identity:
            where[identity] = address
        else:
            if identity not in where:
                where[identity] = search(identity, address)
            if where[identity]:
                write(path, HUE_BRIDGE_IP=where[identity])
                print(f"{path}: the bridge moved from {address} to {where[identity]}; corrected")
            else:
                print(f"{path}: the bridge does not answer anywhere on this network; nothing changed")
                worst = 1
    return worst


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("conf", nargs="+", type=Path)
    parser.add_argument("--learn", metavar="ADDRESS")
    args = parser.parse_args()
    if args.learn:
        identity = bridge_at(args.learn)
        if not identity:
            sys.exit(f"no Hue bridge at {args.learn}")
        for path in args.conf:
            write(path, HUE_BRIDGE_ID=identity, HUE_BRIDGE_IP=args.learn)
        print(f"remembered {identity} at {args.learn}")
        return 0
    return check(args.conf)


if __name__ == "__main__":
    sys.exit(main())
