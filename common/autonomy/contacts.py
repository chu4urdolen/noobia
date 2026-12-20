"""Noobia's one contact book, as data (common/CONTACT-BOOK.md).

The parser every Noob uses: on Nexus it reads the repo copy; on a Noob's own
machine it reads the copy shipped beside the common autonomy code. Each
inhabitant: name, who, route, instructions, address, and the resolved ip,
machine, and probe ports. `contact-book` (common/tools) is its command line.
"""

from __future__ import annotations

import os
from pathlib import Path
import re

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))


# Nexus's forge-presence pushes the current contact book to every remote Noob, here (forge_talk SHARED_FILES).
PUSHED = Path(os.environ.get("NOOBIA_SHARED_DIR", "/var/lib/noobia/forge-talk/shared")) / "CONTACT-BOOK.md"


def book_path() -> Path:
    """The contact book: $NOOBIA_CONTACT_BOOK, Nexus's repo copy, the copy Nexus pushed to this machine,
    or the copy shipped beside this code (oldest: only when nothing newer has arrived)."""
    for candidate in (os.environ.get("NOOBIA_CONTACT_BOOK"), NOOBIA / "common/CONTACT-BOOK.md", PUSHED,
                      Path(__file__).resolve().parent / "CONTACT-BOOK.md"):
        if candidate and Path(candidate).is_file() and os.access(candidate, os.R_OK):
            return Path(candidate)
    return NOOBIA / "common/CONTACT-BOOK.md"


CONTACT_BOOK = book_path()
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


def read(path: Path | None = None) -> dict:
    """{'inhabitants': [...], 'machines': [...]} with addresses resolved."""
    parsed = tables(Path(path or book_path()).read_text(encoding="utf-8"))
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
            "name": row.get("inhabitant", ""),
            "pronouns": "" if row.get("pronouns", "") in NONE else row["pronouns"],
            "who": _plain(row.get("who and where", "")),
            "route": _plain(row.get("current contact route", "")),
            "instructions": "" if row.get("agent instructions", "") in NONE else _plain(row["agent instructions"]),
            "address": "" if address in NONE else address,
            "ip": machine["ip"] if machine else (address if IP.match(address) else None),
            "machine": machine["name"] if machine else None,
            "ports": _ports(row.get("probe ports", "")),
            "finished": row.get("finished", "").strip().lower() in ("yes", "y", "true", "\u2713"),
        })
    return {"inhabitants": inhabitants, "machines": machines}


def get(name: str, path: Path | None = None) -> dict | None:
    book = read(path)
    wanted = name.lower().strip()
    for entry in book["inhabitants"] + book["machines"]:
        if entry["name"].lower() == wanted:
            return entry
    return None
