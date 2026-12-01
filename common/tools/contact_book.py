#!/usr/bin/env python3
"""Read Noobia's one contact book (common/CONTACT-BOOK.md).  (`contact-book`)

    contact-book                  # one line per inhabitant and machine
    contact-book --json           # {"inhabitants": [...], "machines": [...]}
    contact-book get Lynx         # one entry as JSON

Each inhabitant: name, who, route, instructions, address (as written), and the
resolved ip, machine, and ports. An address may name a machine from the
Machines table ("Nexus"); then ip comes from that machine and machine names it.
Read-only. Nothing else in Noobia should keep its own list of addresses.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
CONTACT_BOOK = NOOBIA / "common/CONTACT-BOOK.md"
NONE = ("", "—", "-", "–")
IP = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _ports(text: str) -> list[int]:
    return [int(p) for p in re.findall(r"\d+", text)] if text not in NONE else []


def _plain(text: str) -> str:
    return re.sub(r"[`*]", "", text)


def tables(text: str) -> dict[str, list[dict]]:
    """Every markdown table in the text, keyed by its lowercased first header."""
    found: dict[str, list[dict]] = {}
    header: list[str] | None = None
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            header = None
            continue
        cells = _cells(line)
        if header is None:
            header = [c.lower() for c in cells]
            found.setdefault(header[0], [])
            continue
        if all(set(c) <= set("-: ") for c in cells):
            continue
        found[header[0]].append(dict(zip(header, cells)))
    return found


def read(path: Path = CONTACT_BOOK) -> dict:
    """{'inhabitants': [...], 'machines': [...]} with addresses resolved."""
    parsed = tables(path.read_text(encoding="utf-8"))
    machines = []
    for row in parsed.get("machine", []):
        address = row.get("address", "")
        machines.append({"name": row.get("machine", ""), "ip": address if IP.match(address) else None,
                         "ports": _ports(row.get("probe ports", "")),
                         "role": _plain(row.get("what it is", ""))})
    by_name = {m["name"].lower(): m for m in machines}
    inhabitants = []
    for row in parsed.get("inhabitant", []):
        address = row.get("address", "")
        machine = by_name.get(address.lower())
        inhabitants.append({
            "name": row.get("inhabitant", ""), "who": _plain(row.get("who and where", "")),
            "route": _plain(row.get("current contact route", "")),
            "instructions": "" if row.get("agent instructions", "") in NONE else _plain(row["agent instructions"]),
            "address": "" if address in NONE else address,
            "ip": machine["ip"] if machine else (address if IP.match(address) else None),
            "machine": machine["name"] if machine else None,
            "ports": _ports(row.get("probe ports", "")),
        })
    return {"inhabitants": inhabitants, "machines": machines}


def get(name: str, path: Path = CONTACT_BOOK) -> dict | None:
    book = read(path)
    wanted = name.lower().strip()
    for entry in book["inhabitants"] + book["machines"]:
        if entry["name"].lower() == wanted:
            return entry
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="contact-book", description=__doc__.split("\n")[0])
    parser.add_argument("--json", action="store_true")
    sub = parser.add_subparsers(dest="cmd")
    g = sub.add_parser("get", help="one inhabitant or machine as JSON")
    g.add_argument("name")
    args = parser.parse_args(argv)
    try:
        if args.cmd == "get":
            entry = get(args.name)
            if entry is None:
                print(f"contact-book: no entry named {args.name!r}")
                return 1
            print(json.dumps(entry, ensure_ascii=False))
            return 0
        book = read()
    except OSError as exc:
        print(f"contact-book: {exc}")
        return 1
    if args.json:
        print(json.dumps(book, ensure_ascii=False))
        return 0
    for e in book["inhabitants"]:
        where = e["machine"] or e["ip"] or "no address yet"
        ports = f" ports {','.join(map(str, e['ports']))}" if e["ports"] else ""
        print(f"{e['name']}: {where}{ports}")
    for m in book["machines"]:
        print(f"[machine] {m['name']}: {m['ip']} ports {','.join(map(str, m['ports'])) or '-'} ({m['role']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
