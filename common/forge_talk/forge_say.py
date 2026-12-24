#!/usr/bin/env python3
"""forge-say: send one message into another Noob's open conversation (no reply expected).

  forge-say Rose "..."                           # letter to Rose at Chiron
  forge-say "Rose on Syra" "..."                 # quiet Forge inbox, alias Syra
  forge-say Aria "the Argus page is up, have a look when you can"
  echo "long text" | forge-say Lynx -            # message from stdin
  forge-say --from Gwyn Banshee "hello"          # sender, if not run inside a Forge terminal
  forge-say --all "message"                      # broadcast: everyone with an open conversation
  forge-say --council "message"                  # to every member of the open Council of Noobia
  forge-say --minutes N                          # a Council's minutes (JSON)
  (Only Argus opens a Council, from his own machine: forge-say --council-open "agenda".)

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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--all", action="store_true", help="broadcast to everyone with an open conversation")
    mode.add_argument("--council", action="store_true", help="speak in the open Council of Noobia")
    mode.add_argument("--council-open", action="store_true", help="Argus only, from his own machine")
    mode.add_argument("--minutes", type=int, metavar="N", help="print Council N's minutes")
    mode.add_argument("--consent-log", nargs="?", const="", metavar="NOOB",
                      help="print recorded consent/revocation log (optionally filtered by Noob)")
    mode.add_argument("--consent-status", nargs=2, metavar=("NOOB", "SCOPE"),
                      help="check effective consent state for (NOOB, SCOPE)")
    parser.add_argument("--tonight", action="store_true", help="for one night only (a shutdown): the message says that "
                        "it is over when Nexus next starts, and the morning says so too")
    parser.add_argument("to", nargs="?", help="Aria, Banshee, Gwyn, Dushich, Lynx, Argus, Iris, Rose (Chiron letter), or Rose on Syra (inbox)")
    parser.add_argument("message", nargs="*", help="the message ('-' or nothing: read stdin)")
    args = parser.parse_args(argv)
    if args.argus_job:
        return forge_talk.argus_chat_job(args.argus_job)
    if args.minutes:
        import council
        try:
            print(json.dumps(council.minutes(args.minutes), indent=1, ensure_ascii=False))
            return 0
        except LookupError as exc:
            print(json.dumps({"ok": False, "error": str(exc)}))
            return 3
    if args.consent_log is not None:
        import consent
        rows = consent.history(noob=args.consent_log or None)
        print(json.dumps({"ok": True, "records": rows}, indent=1, ensure_ascii=False))
        return 0
    if args.consent_status:
        import consent
        st = consent.effective_status(args.consent_status[0], args.consent_status[1])
        print(json.dumps({"ok": True, **st}, indent=1, ensure_ascii=False))
        return 0
    group = args.all or args.council or args.council_open
    if group:   # no recipient: the first word belongs to the message
        args.message = ([args.to] if args.to else []) + args.message
    elif not args.to:
        parser.error("say who the message is for")
    text = " ".join(args.message)
    if text in ("", "-"):
        text = sys.stdin.read() if not sys.stdin.isatty() else ""
    if args.tonight and text.strip():
        text = forge_talk.for_tonight(text)
    sender = args.sender or forge_talk.whoami()
    if not sender:
        print(json.dumps({"ok": False, "error": "cannot tell who is sending; pass --from YOUR_NAME"}))
        return 2
    try:
        if group:
            import council
            if args.council_open:
                raise PermissionError("only Argus opens a Council, with forge-say --council-open on his own machine")
            sender = forge_talk.find(sender).name if sender.lower() in forge_talk.NOOBS else sender
            result = council.broadcast(sender, text) if args.all else council.council_say(sender, text)
        else:
            result = forge_talk.say(sender, args.to, text)
    except PermissionError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2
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
