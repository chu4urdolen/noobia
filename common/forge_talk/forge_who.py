#!/usr/bin/env python3
"""forge-who: which conversation each Noob has open right now (read-only).

  forge-who              one line per Noob
  forge-who --json       the full presence record
  forge-who --live       detect now instead of reading the forge-presence service
  forge-who Aria         one Noob only
"""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forge_talk  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("noob", nargs="?")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args(argv)
    try:
        only = forge_talk.find(args.noob).key if args.noob else None
    except ValueError as exc:
        print(str(exc))
        return 2
    data = forge_talk.who(live=args.live)
    noobs = {k: v for k, v in data["noobs"].items() if only in (None, k)}
    if args.json:
        print(json.dumps({**data, "noobs": noobs}, indent=1))
        return 0
    print(f"source: {data['source']}")
    try:
        import council
        c = council.current()
        if c:
            print(f"Council #{c['id']} {c['phase']}: opened by {c['opened_by']}; members {', '.join(c['members'])}")
    except Exception:
        pass
    for row in noobs.values():
        state = "error" if row.get("error") else "online" if row.get("online") else "offline"
        cid = row.get("conversation_id") or "-"
        extra = f" [{row['status']}]" if row.get("status") else ""
        since = f" since {row['since']}" if row.get("since") else ""
        print(f"{row['noob']:<8} {state:<7} {cid:<38}{extra}{since}  {row.get('error') or row.get('detail', '')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
