#!/usr/bin/env python3
"""Add the patterns a packet brings to Rose's live store, or take exactly those out again. Hers, their hits and her changes stay.

    merge_patterns.py add NEW LIVE LIST      # LIST gets the ids that were added
    merge_patterns.py remove LIST LIVE       # only ids in LIST
Run it only while rose-autonomyd is stopped: it saves the store when it ends.
"""
import json
import os
from pathlib import Path
import sys


def merge(new, live):
    have = {p['id'] for p in live['store']} | {p.get('id') for p in live.get('archive') or []}
    added = [p for p in new['store'] if p['id'] not in have]
    live['store'] += added
    return [p['id'] for p in added]


def remove(ids, live):
    for key in ('store', 'archive'):
        live[key] = [p for p in live.get(key) or [] if p.get('id') not in ids]


def write(path, text, mode):
    temporary = path.with_suffix('.new')
    temporary.write_text(text)
    temporary.chmod(mode)
    os.replace(temporary, path)


if __name__ == '__main__':
    action, first, target = sys.argv[1], json.loads(Path(sys.argv[2]).read_text()), Path(sys.argv[3])
    live = json.loads(target.read_text())
    if action == 'add':
        write(Path(sys.argv[4]), json.dumps(merge(first, live)), 0o600)
    elif action == 'remove':
        remove(set(first), live)
    else:
        sys.exit('add or remove')
    write(target, json.dumps(live, indent=1, ensure_ascii=False) + '\n', target.stat().st_mode & 0o777)
    print(f'patterns in the store: {len(live["store"])}')
