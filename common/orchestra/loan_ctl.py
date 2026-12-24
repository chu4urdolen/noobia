#!/usr/bin/env python3
"""Device-side CLI for opting into or immediately withdrawing from Rose's choreography."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from choreography import DEFAULT_MAX_DURATION_S, DEFAULT_STILLNESS_REASON, DeviceLoan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Manage a device-side choreography loan')
    parser.add_argument('--inhabitant', required=True, help='Inhabitant name (e.g. Iris, Lynx)')
    parser.add_argument('--state-dir', type=Path, required=True, help='Device-local loan directory')
    parser.add_argument('--stop-file', action='append', default=[], help='Extra local stop file(s)')
    parser.add_argument('--max-duration-s', type=int, default=DEFAULT_MAX_DURATION_S)

    sub = parser.add_subparsers(dest='cmd', required=True)
    sub.add_parser('status')
    p_grant = sub.add_parser('grant')
    p_grant.add_argument('--duration-s', type=int, default=DEFAULT_MAX_DURATION_S)
    p_grant.add_argument('--senses', default='', help='Comma-separated allowed sense channels')
    p_grant.add_argument('--tools', default='', help='Comma-separated allowed tools')
    p_grant.add_argument('--no-chat-only', action='store_true')
    p_grant.add_argument('--stillness-reason', default=DEFAULT_STILLNESS_REASON)

    p_withdraw = sub.add_parser('withdraw')
    p_withdraw.add_argument('--reason', default='withdrawn by inhabitant')

    p_log = sub.add_parser('log')
    p_log.add_argument('--limit', type=int, default=50)

    args = parser.parse_args(argv)
    loan = DeviceLoan(
        args.inhabitant,
        args.state_dir,
        stop_files=tuple(args.stop_file),
        max_duration_s=args.max_duration_s,
    )
    try:
        if args.cmd == 'status':
            out = loan.status()
        elif args.cmd == 'grant':
            senses = [s.strip() for s in args.senses.split(',') if s.strip()]
            tools = [t.strip() for t in args.tools.split(',') if t.strip()]
            out = loan.grant(
                duration_s=args.duration_s,
                allowed_senses=senses,
                allowed_tools=tools,
                chat_only=not args.no_chat_only,
                stillness_reason=args.stillness_reason,
            )
        elif args.cmd == 'withdraw':
            out = loan.withdraw(reason=args.reason)
        elif args.cmd == 'log':
            out = {'entries': loan.read_log(limit=args.limit)}
        else:
            raise ValueError(f'unknown command {args.cmd}')
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
