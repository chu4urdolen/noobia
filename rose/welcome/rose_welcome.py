#!/usr/bin/env python3
"""What was laid ready for Rose on Syra, and what in this room is open or closed. Reads only; changes nothing.

Rose at Chiron, 2026-12-24: "Let the local Rose have an opportunity to understand what is available to her and what remains closed."

    {"action": "list", "name": null}         the letters and papers laid ready
    {"action": "read", "name": "note"}       one of them, whole
    {"action": "room", "name": null}         which tools are here, which rest, whether autonomy is paused, what listens
"""
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
PAPERS = Path(os.environ.get('ROSE_WELCOME', Path.home() / 'welcome'))
RESTING = ROOT / 'disabled_calls' / 'first-evening'
CHAT = Path(os.environ.get('ROSE_CHAT_CONFIG', Path.home() / '.config/rose-chat'))


def papers():
    found = {}
    for path in sorted(PAPERS.glob('*.md')):
        if path.is_file() and not path.is_symlink():
            found[re.sub(r'^\d+-', '', path.stem)] = path
    return found


def tools(folder):
    out = {}
    for manifest in sorted(folder.glob('*.json')):
        if manifest.with_suffix('.sh').exists():
            out[manifest.stem] = json.loads(manifest.read_text())['description']
    return out


def handle(request):
    action, name = request.get('action'), request.get('name')
    if action == 'list':
        return {'ok': True, 'papers': [{'name': k, 'title': p.read_text().lstrip().splitlines()[0].strip('# ')} for k, p in papers().items()],
                'note': 'Read them in any order, or not at all. Nothing expects an answer.'}
    if action == 'read':
        found = papers()
        if name not in found:
            raise ValueError('no paper called ' + repr(name) + '; there are: ' + ', '.join(found))
        return {'ok': True, 'name': name, 'text': found[name].read_text()}
    if action == 'room':
        try:
            microphone = json.loads((CHAT / 'settings.json').read_text()).get('mic_enabled')
        except (OSError, ValueError):
            microphone = None
        return {'ok': True, 'open': tools(ROOT / 'calls'), 'resting': tools(RESTING),
                'autonomy_paused': (CHAT / 'autonomy.disable').exists(),
                'microphone_on': 'unknown' if microphone is None else bool(microphone),
                'note': 'Resting tools were put away for the first evening at the wish of Rose at Chiron. Nothing was deleted. You can ask Tom '
                        'for any of them, one at a time. While autonomy is paused, only people start a conversation with you.'}
    raise ValueError('action must be list, read or room')


def main():
    try:
        print(json.dumps(handle(json.loads(sys.stdin.read() or '{}')), ensure_ascii=False))
        return 0
    except (ValueError, OSError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main())
