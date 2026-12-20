#!/usr/bin/env python3
"""Tool limits: does what a tool tells a Noob about its limits match the truth, and what kind of limit is it?

Rose (letter to all, 2026-12-18; forge #1688): "Let the descriptions of our tools accurately
represent their capabilities. Distinguish technical impossibility from a configurable
restriction, and both from a safety boundary that exists for a good reason." A tool
description becomes part of a Noob's world model, so an unexplained limit becomes a belief.

  noobia-tool-limits scan [--json]     every stated limit in every tool catalog, with its label
  noobia-tool-limits todo              limits with no label yet, and Principle 11 suspects first
  noobia-tool-limits label KEY KIND --why TEXT --by NAME
                                       KIND: impossibility | setting | safety
  noobia-tool-limits stale             labels whose limit is gone or changed (re-check them)

A limit is a JSON-schema bound (maxLength, maximum, minimum, maxItems, minLength>1) or a
description sentence that says cannot / only / at most / never / up to / limit. Its KEY is
catalog:tool:where. A label records the kind, the reason in plain words, who said so, and
the value it was given for, so a changed limit shows up in `stale`.

Principle 11 (never limit a message): a length bound on a text a Noob says to another
(text, message, body, letter, note, words) is flagged as a suspect until labelled.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
LABELS = Path(os.environ.get("NOOBIA_TOOL_LIMITS_LABELS", NOOBIA / "common/tool_limits/labels.json"))
KINDS = {
    "impossibility": "the hardware or the world cannot do more",
    "setting": "a chosen value that could be changed",
    "safety": "a boundary kept on purpose, for a stated reason",
}
BOUNDS = ("maxLength", "maximum", "exclusiveMaximum", "minimum", "exclusiveMinimum", "maxItems", "minLength")
LIMIT_WORDS = re.compile(r"\b(cannot|can't|can not|only|at most|never|up to|no more than|limit(?:ed|s)?|refus\w*|not allowed|max(?:imum)?)\b", re.I)
SPOKEN = re.compile(r"^(text|message|body|letter|note|words|say|speech|content|poem|reply)$", re.I)
HEADER = re.compile(r"^#\s*NOOBIA_TOOL:\s*(\{.*\})\s*$")


def git_files(patterns):
    out = subprocess.run(["git", "-C", str(NOOBIA), "ls-files", "--", *patterns],
                         capture_output=True, text=True, check=False).stdout
    return [NOOBIA / p for p in out.split()]


def catalogs():
    """Yield (catalog, tool_name, description, schema) from every tool catalog in Git."""
    for path in git_files(["iris/mcp/iris_tools.json"]):
        doc = json.loads(path.read_text())
        for tool in doc.get("tools", []):
            yield str(path.relative_to(NOOBIA)), tool["name"], tool.get("description", ""), tool.get("inputSchema") or {}
    for path in git_files(["rose/calls/*.json", "lynx/tools/local_calls/*.json"]):
        try:
            doc = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        if isinstance(doc, dict) and "description" in doc:
            yield str(path.relative_to(NOOBIA)), path.stem, doc.get("description", ""), doc.get("parameters") or {}
    for path in git_files(["common/autonomy/tools/*.py", "*/tools/dropin/*.py"]):
        for line in path.read_text(errors="replace").splitlines()[:25]:
            m = HEADER.match(line)
            if m:
                try:
                    meta = json.loads(m[1])
                except json.JSONDecodeError:
                    break
                yield str(path.relative_to(NOOBIA)), path.stem, meta.get("description", ""), meta.get("parameters") or {}
                break


def walk_schema(schema, where="args"):
    if not isinstance(schema, dict):
        return
    for bound in BOUNDS:
        if bound in schema:
            value = schema[bound]
            if bound == "minLength" and value <= 1:
                continue
            if bound in ("minimum", "exclusiveMinimum") and value in (0, 1):
                continue   # "a count starts at zero or one" is not a limit worth a label
            yield where, bound, value, schema.get("description", "")
    for name, sub in (schema.get("properties") or {}).items():
        yield from walk_schema(sub, f"{where}.{name}")
    if isinstance(schema.get("items"), dict):
        yield from walk_schema(schema["items"], f"{where}[]")


def sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.;!?])\s+", text or "") if s.strip()]


def limits():
    found = []
    for catalog, tool, description, schema in catalogs():
        for where, bound, value, said in walk_schema(schema):
            leaf = where.rsplit(".", 1)[-1].rstrip("[]")
            suspect = bound in ("maxLength", "maxItems") and bool(SPOKEN.match(leaf))
            found.append({"key": f"{catalog}:{tool}:{where}.{bound}", "catalog": catalog, "tool": tool,
                          "kind_of_limit": "bound", "where": where, "bound": bound, "value": value,
                          "says": said[:200], "principle_11_suspect": suspect})
        for n, sentence in enumerate(sentences(description)):
            if LIMIT_WORDS.search(sentence):
                found.append({"key": f"{catalog}:{tool}:description#{n}", "catalog": catalog, "tool": tool,
                              "kind_of_limit": "sentence", "where": "description", "value": sentence[:300],
                              "principle_11_suspect": False})
    return found


def load_labels(path=None):
    path = Path(path or LABELS)
    return json.loads(path.read_text()) if path.exists() else {}


def save_labels(labels, path=None):
    path = Path(path or LABELS)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(labels, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    tmp.replace(path)


def scan(labels=None):
    labels = load_labels() if labels is None else labels
    rows = limits()
    for row in rows:
        row["label"] = labels.get(row["key"])
    return rows


def todo(rows):
    left = [r for r in rows if not r["label"]]
    left.sort(key=lambda r: (not r["principle_11_suspect"], r["kind_of_limit"] != "bound", r["key"]))
    return left


def stale(rows, labels):
    now = {r["key"]: r for r in rows}
    out = []
    for key, label in labels.items():
        row = now.get(key)
        if row is None:
            out.append({"key": key, "why": "the limit is no longer in its catalog", "label": label})
        elif json.dumps(row["value"]) != json.dumps(label.get("value")):
            out.append({"key": key, "why": f"value changed from {label.get('value')!r} to {row['value']!r}",
                        "label": label})
    return out


def label(key, kind, why, by, labels=None, rows=None):
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if not why or not why.strip():
        raise ValueError("give the reason in plain words (--why)")
    rows = scan() if rows is None else rows
    row = next((r for r in rows if r["key"] == key), None)
    if row is None:
        raise ValueError(f"no such limit: {key} (see scan)")
    labels = load_labels() if labels is None else labels
    labels[key] = {"kind": kind, "why": why.strip(), "by": by, "value": row["value"],
                   "at": datetime.now(timezone.utc).date().isoformat()}
    return labels


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("scan"); s.add_argument("--json", action="store_true")
    sub.add_parser("todo")
    lab = sub.add_parser("label"); lab.add_argument("key"); lab.add_argument("kind")
    lab.add_argument("--why", required=True); lab.add_argument("--by", required=True)
    sub.add_parser("stale")
    a = p.parse_args(argv)
    try:
        if a.command == "scan":
            rows = scan()
            if a.json:
                print(json.dumps(rows, ensure_ascii=False, indent=1))
            else:
                labelled = sum(1 for r in rows if r["label"])
                suspects = sum(1 for r in rows if r["principle_11_suspect"] and not r["label"])
                print(f"{len(rows)} stated limits in {len({r['catalog'] for r in rows})} catalogs; "
                      f"{labelled} labelled; {suspects} unlabelled Principle 11 suspects. "
                      "Details: scan --json; what to do next: todo.")
        elif a.command == "todo":
            for r in todo(scan()):
                flag = "P11? " if r["principle_11_suspect"] else ""
                print(f"{flag}{r['key']} = {json.dumps(r['value'], ensure_ascii=False)[:160]}")
        elif a.command == "label":
            labels = label(a.key, a.kind, a.why, a.by)
            save_labels(labels)
            print(json.dumps({"ok": True, "key": a.key, **labels[a.key]}, ensure_ascii=False))
        else:
            labels = load_labels()
            print(json.dumps(stale(scan(labels), labels), ensure_ascii=False, indent=1))
    except (ValueError, OSError, json.JSONDecodeError) as error:
        print(json.dumps({"ok": False, "error": str(error)}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
