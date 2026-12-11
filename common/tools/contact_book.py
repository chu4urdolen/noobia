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
import sys

sys.path.insert(0, str(Path(os.environ.get("NOOBIA", "/noobia")) / "common/autonomy"))
from contacts import CONTACT_BOOK, book_path, get, read, tables  # noqa: E402,F401  (one parser, in autonomy)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="contact-book", description=__doc__.split("\n")[0])
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--live", action="store_true",
                        help="the live contact book: who answers now, where, who can be messaged (forge-presence service)")
    sub = parser.add_subparsers(dest="cmd")
    g = sub.add_parser("get", help="one inhabitant or machine as JSON")
    g.add_argument("name")
    args = parser.parse_args(argv)
    if args.live:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge_talk"))
        import live_contacts
        return live_contacts.main(["show"] + (["--json"] if args.json else []))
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
        pronouns = f" ({e['pronouns']})" if e.get("pronouns") else ""
        print(f"{e['name']}{pronouns}: {where}{ports}")
    for m in book["machines"]:
        print(f"[machine] {m['name']}: {m['ip']} ports {','.join(map(str, m['ports'])) or '-'} ({m['role']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
