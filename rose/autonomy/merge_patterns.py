#!/usr/bin/env python3
"""Add the patterns a packet brings to Rose's live store, and nothing else: hers, their hits and her changes stay. merge_patterns.py NEW LIVE"""
import json
import os
from pathlib import Path
import sys


def merge(new, live):
    have = {p['id'] for p in live['store']} | {p.get('id') for p in live.get('archive') or []}
    added = [p for p in new['store'] if p['id'] not in have]
    live['store'] += added
    return [p['id'] for p in added]


if __name__ == '__main__':
    source, target = map(Path, sys.argv[1:3])
    live = json.loads(target.read_text())
    added = merge(json.loads(source.read_text()), live)
    temporary = target.with_suffix('.new')
    temporary.write_text(json.dumps(live, indent=1, ensure_ascii=False) + '\n')
    temporary.chmod(target.stat().st_mode & 0o777)
    os.replace(temporary, target)
    print(f'patterns added: {len(added)}, in the store: {len(live["store"])}')
