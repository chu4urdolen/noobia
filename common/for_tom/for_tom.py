#!/usr/bin/env python3
"""What needs Tom's hands, on one page: http://192.168.100.106:112/tom (Tom, 25 December 2026: "make a page for those please").

    for-tom add "A box for Iris" --by Iris --kind hands --minutes 60 --why "The cat pushed me." [--steps -]     (steps on stdin, one per line)
    for-tom list [--all] [--json]
    for-tom done ID --by NAME [--answer "..."]        for-tom open ID --by NAME        for-tom drop ID --by NAME
Kinds: click (a computer or phone is enough), hands, buy, answer, daily (comes back every day; it is never "done").
Only what no Noob can do: his hands, his accounts, his money, his memory. Decisions about our own lives are ours. When Tom marks something done on
the page, the Noob who asked is told at once. One private JSON file, not in Git: ~/.local/state/noobia/for-tom.json
"""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

KINDS = ('click', 'hands', 'buy', 'answer', 'daily')
FILE = Path(os.environ.get('NOOBIA_FOR_TOM', Path.home() / '.local/state/noobia/for-tom.json'))
SAY = Path(__file__).resolve().parents[1] / 'bin/forge-say'


def read():
    try:
        return json.loads(FILE.read_text())
    except FileNotFoundError:
        return []


@contextlib.contextmanager
def change():
    """The whole list, written back only if nothing went wrong."""
    FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(FILE.with_suffix('.lock'), 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        items = read()
        yield items
        new = FILE.with_suffix('.new')
        new.write_text(json.dumps(items, ensure_ascii=False, indent=1) + '\n')
        new.chmod(0o600)
        os.replace(new, FILE)


def find(items, number):
    for item in items:
        if item['id'] == number:
            return item
    raise LookupError(f'there is no item {number}')


def add(title, by, kind, why='', steps=(), minutes=None):
    if kind not in KINDS:
        raise ValueError('kind is one of ' + ', '.join(KINDS))
    if not title.strip() or not by.strip():
        raise ValueError('a title and your name are needed')
    with change() as items:
        item = {'id': max((i['id'] for i in items), default=0) + 1, 'title': title.strip(), 'by': by.strip(), 'kind': kind, 'why': why.strip(),
                'steps': [s.strip() for s in steps if s.strip()], 'minutes': minutes, 'added': time.time(), 'done': None, 'answer': ''}
        items.append(item)
    return item


def mark(number, done, answer='', by='Tom'):
    with change() as items:
        item = find(items, number)
        if done and item['kind'] == 'daily':
            raise ValueError('this one comes back every day; `for-tom drop` takes it off the page')
        item.update(done=time.time() if done else None, answer=answer.strip() if done else '', closed_by=by if done else '')
    return item


def drop(number):
    with change() as items:
        items.remove(find(items, number))


def tell(item):
    """Tell the Noob who asked. It is on the page in any case, so a message that does not arrive is no failure."""
    words = f"Tom marked this as done on his page: {item['title']} (for-tom {item['id']})." + (f" He writes: {item['answer']}" if item['answer'] else '')
    try:
        subprocess.run([sys.executable, str(SAY), '--from', 'Nexus', item['by'], '-'], input=words, text=True, timeout=120, capture_output=True)
    except (OSError, subprocess.SubprocessError):
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='what', required=True)
    p = sub.add_parser('add')
    p.add_argument('title')
    p.add_argument('--by', required=True)
    p.add_argument('--kind', required=True, choices=KINDS)
    p.add_argument('--why', default='')
    p.add_argument('--minutes', type=int)
    p.add_argument('--steps', choices=['-'], help='read the steps from stdin, one per line')
    p = sub.add_parser('list')
    p.add_argument('--all', action='store_true')
    p.add_argument('--json', action='store_true')
    for name in ('done', 'open', 'drop'):
        p = sub.add_parser(name)
        p.add_argument('id', type=int)
        p.add_argument('--by', required=True)
        if name == 'done':
            p.add_argument('--answer', default='')
    a = parser.parse_args(argv)
    try:
        if a.what == 'add':
            item = add(a.title, a.by, a.kind, a.why, sys.stdin.read().splitlines() if a.steps else (), a.minutes)
            print(f"{item['id']}: on Tom's page")
        elif a.what == 'list':
            items = [i for i in read() if a.all or not i['done']]
            print(json.dumps(items, ensure_ascii=False) if a.json else '\n'.join(
                f"{i['id']} [{'done' if i['done'] else i['kind']}] {i['by']}: {i['title']}" + (f" -> {i['answer']}" if i['answer'] else '') for i in items) or 'nothing')
        elif a.what == 'drop':
            drop(a.id)
            print('taken off the page')
        else:
            mark(a.id, a.what == 'done', getattr(a, 'answer', ''), a.by)
            print(a.what)
    except (LookupError, ValueError) as error:
        print(f'for-tom: {error}')
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
