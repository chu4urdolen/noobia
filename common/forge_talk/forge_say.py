#!/usr/bin/env python3
"""forge-say: send one message into another Noob's open conversation (no reply expected).

  forge-say Aria "the Argus page is up, have a look when you can"
  echo "long text" | forge-say Lynx -            # message from stdin
  forge-say --from Gwyn Banshee "hello"          # sender, if not run inside a Forge terminal

The message arrives on the same channel as Noob's own words, as "<YourName>: <message>".
Prints one JSON line. Exit 0 sent; 3 the Noob is offline or has no open conversation
(nothing sent); 2 bad input; 1 delivery failed.
"""

import argparse
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forge_talk  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--from", dest="sender", help="your name (default: the Forge terminal you run in)")
    parser.add_argument("--argus-job", type=int, help=argparse.SUPPRESS)
    parser.add_argument("to", nargs="?", help="Aria, Banshee, Gwyn, Dushich, Lynx, or Argus")
    parser.add_argument("message", nargs="*", help="the message ('-' or nothing: read stdin)")
    args = parser.parse_args(argv)
    if args.argus_job:
        return forge_talk.argus_chat_job(args.argus_job)
    if not args.to:
        parser.error("say who the message is for")
    text = " ".join(args.message)
    if text in ("", "-"):
        text = sys.stdin.read(forge_talk.MAX_CHARS * 4 + 1) if not sys.stdin.isatty() else ""
    sender = args.sender or forge_talk.whoami()
    if not sender:
        print(json.dumps({"ok": False, "error": "cannot tell who is sending; pass --from YOUR_NAME"}))
        return 2
    try:
        result = forge_talk.say(sender, args.to, text)
    except LookupError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 3
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"delivery failed: {exc}"}))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
