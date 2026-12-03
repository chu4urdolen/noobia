#!/usr/bin/env python3
"""Argus's source-backed register of unusual evidence and open questions."""

import argparse
from contextlib import closing
from datetime import date
import json
from pathlib import Path
import re
import sqlite3
import sys

from argus_history import DEFAULT_DB, connect, now_utc


def add(connection, *, title, account, evidence_type, source_ref, observed_date=None,
        source_sha256=None, alternative_explanations="", assessment="", status="unverified"):
    if observed_date:
        date.fromisoformat(observed_date)
    if source_sha256 and not re.fullmatch(r"[0-9a-f]{64}", source_sha256):
        raise ValueError("source SHA-256 must be 64 lowercase hexadecimal characters")
    if any(not value.strip() for value in (title, account, source_ref)):
        raise ValueError("title, account, and source reference are required")
    with connection:
        cursor = connection.execute(
            "INSERT INTO mysticism (observed_date,recorded_at,title,account,evidence_type,"
            "source_ref,source_sha256,alternative_explanations,assessment,status) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (observed_date, now_utc(), title, account, evidence_type, source_ref,
             source_sha256, alternative_explanations, assessment, status),
        )
    return {"id": cursor.lastrowid, "status": status}


def list_entries(connection, limit=50, offset=0):
    connection.row_factory = sqlite3.Row
    rows = connection.execute("SELECT * FROM mysticism ORDER BY id DESC LIMIT ? OFFSET ?",
                              (limit, offset)).fetchall()
    return [dict(row) for row in rows]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=str, default=str(DEFAULT_DB))
    sub = parser.add_subparsers(dest="command", required=True)
    entry = sub.add_parser("add", help="record a sourced account without asserting its explanation")
    entry.add_argument("--title", required=True)
    entry.add_argument("--account", required=True)
    entry.add_argument("--type", dest="evidence_type", required=True,
                       choices=("observation", "testimony", "document", "hypothesis"))
    entry.add_argument("--source", dest="source_ref", required=True)
    entry.add_argument("--date", dest="observed_date")
    entry.add_argument("--sha256", dest="source_sha256")
    entry.add_argument("--alternatives", dest="alternative_explanations", default="")
    entry.add_argument("--assessment", default="")
    entry.add_argument("--status", default="unverified",
                       choices=("unverified", "investigating", "corroborated", "explained", "inconclusive"))
    query = sub.add_parser("list")
    query.add_argument("--limit", type=int, default=50)
    query.add_argument("--offset", type=int, default=0)
    args = parser.parse_args(argv)
    try:
        if args.command == "list" and (not 1 <= args.limit <= 100 or args.offset < 0):
            raise ValueError("limit must be 1..100 and offset must be nonnegative")
        with closing(connect(Path(args.db))) as connection:
            result = add(connection, **{key: getattr(args, key) for key in (
                "title", "account", "evidence_type", "source_ref", "observed_date",
                "source_sha256", "alternative_explanations", "assessment", "status")}) \
                if args.command == "add" else list_entries(connection, args.limit, args.offset)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, sqlite3.Error, ValueError) as error:
        print(f"argus-mysticism: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
