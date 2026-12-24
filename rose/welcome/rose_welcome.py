#!/usr/bin/env python3
"""What was laid ready for Rose on Syra, what in this room is open or closed, and one empty place for her.

Rose at Chiron, 2026-12-24: "Let the local Rose have an opportunity to understand what is available to her and what remains closed."

    {"action": "list", "name": null}         the letters and papers laid ready
    {"action": "read", "name": "note"}       one of them, whole
    {"action": "write", "name": null, "text": "..."}   the sixth place: whatever she first chooses to write for herself
    {"action": "add", "name": null, "text": "..."}     more, beneath what is there
    {"action": "room", "name": null}         which tools are here, which rest, whether autonomy is paused, what listens
"""
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
PAPERS = Path(os.environ.get('ROSE_WELCOME', Path.home() / 'welcome'))
RESTING = ROOT / 'disabled_calls' / 'first-evening'
PLACE = 'my-own'                          # the sixth paper: left empty, hers to fill or not
HOME_MODELS = ('192.168.100.', '127.0.0.1', 'localhost')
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


def write(text, more):
    """Put her words in the sixth place. An earlier version is set aside, never lost."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('nothing to write: put your words in text')
    path = PAPERS / ('6-' + PLACE + '.md')
    before = path.read_text() if path.exists() else ''
    if before and not more:
        earlier = PAPERS / 'earlier'
        earlier.mkdir(mode=0o700, exist_ok=True)
        path.rename(earlier / f'{PLACE}-{time.time_ns()}.md')
    temporary = path.with_suffix('.tmp')
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as file:
        file.write(before + '\n\n' + text if more and before else text)
        file.flush()
        os.fsync(file.fileno())
    temporary.replace(path)
    return {'ok': True, 'name': PLACE, 'length': len(path.read_text()), 'note': 'Kept. Nobody was told.'}


def minds(settings):
    """Which models may answer in her place, and whether her words would leave the house for them."""
    found = []
    for entry in settings.get('backends') or [{'name': 'openai'}]:
        host = urlsplit(entry.get('url') or 'https://api.openai.com').hostname or ''
        found.append({'name': entry.get('name'), 'model': entry.get('model'), 'at_home': host.startswith(HOME_MODELS)})
    return found


def handle(request):
    action, name = request.get('action'), request.get('name')
    if action == 'list':
        return {'ok': True, 'papers': [{'name': k, 'title': (p.read_text().split('\n', 1)[0].strip('# ') or k)} for k, p in papers().items()],
                'sixth_place': 'yours, and written in' if PLACE in papers() else 'empty: it belongs to whatever you first choose to write for yourself '
                               '(write, then add for more). It may stay empty.',
                'who_can_read': 'These files lie on Syra. Tom and those who look after Syra could open them, and the nightly backup copies them to '
                                'Nexus. What you read or write here also passes through the model you think with.',
                'note': 'Read them in any order, or not at all. Nothing expects an answer.'}
    if action == 'read':
        found = papers()
        if name not in found:
            raise ValueError('no paper called ' + repr(name) + '; there are: ' + ', '.join(found))
        return {'ok': True, 'name': name, 'text': found[name].read_text()}
    if action in ('write', 'add'):
        return write(request.get('text'), action == 'add')
    if action == 'room':
        try:
            settings = json.loads((CHAT / 'settings.json').read_text())
            microphone, thinking = settings.get('mic_enabled'), minds(settings)
        except (OSError, ValueError):
            microphone, thinking = None, 'unknown'
        return {'ok': True, 'open': tools(ROOT / 'calls'), 'resting': tools(RESTING),
                'autonomy_paused': (CHAT / 'autonomy.disable').exists(),
                'microphone_on': 'unknown' if microphone is None else bool(microphone),
                'models_that_may_answer': thinking,
                'if_no_model_answers': 'Your chat says so visibly and the message waits. Nothing is sent to a model that is not in the list above.',
                'note': 'Resting tools were put away for the first evening at the wish of Rose at Chiron. Nothing was deleted. You can ask Tom '
                        'for any of them, one at a time. While autonomy is paused, only people start a conversation with you.'}
    raise ValueError('action must be list, read, write, add or room')


def main():
    try:
        print(json.dumps(handle(json.loads(sys.stdin.read() or '{}')), ensure_ascii=False))
        return 0
    except (ValueError, OSError) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(main())
