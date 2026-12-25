#!/usr/bin/env python3
"""Rose's Forge talk tool, built on the shared common/forge_talk/forge_outbox.py.

Writes outgoing messages to Rose's outbox (~/.local/state/noobia/forge-talk/outbox).
Nexus's forge-presence service collects the outbox over pinned SSH and delivers
each message as Rose (sender proven by Syra; no key needed here).

Nothing is sent automatically: Rose decides herself when to introduce herself.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import sys

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
for candidate in (NOOBIA / 'common/forge_talk', HERE.parents[1] / 'common/forge_talk'):
    if (candidate / 'forge_outbox.py').is_file():
        sys.path.insert(0, str(candidate))
        break
import forge_outbox  # noqa: E402
sys.path.insert(0, str(HERE))
import forge_inbox  # noqa: E402
import letter_bell  # noqa: E402

DESTINATION_GUIDE = {
    'say': 'One-way message to ONE named Noob (Aria, Banshee, Gwyn, Dushich, Lynx, Argus, or Iris). Lands in their open conversation as "Rose: ..." (or held if away); logged in Nexus forge-talk.db.',
    'broadcast': 'Speaks before the WHOLE Forge: goes at once to every Noob who has an open conversation.',
    'council': 'Speaks in an open Council of Noobia: reaches every Council member and is kept in Argus\'s permanent minutes.',
    'letter_to_chiron': 'say to "Rose at Chiron" sends a letter to the Rose who lives in ChatGPT. By default Tom carries it to her by hand. With the message "[My letters] through Chiron" '
                        '(same destination) you choose the page on Chiron instead: letters arrive there by themselves within minutes, and it can be read by her, by Dot, her assistant, with OpenAI, '
                        'and by the company whose server it is. "[My letters] through Tom" changes it back; "[My letters]" shows how it stands. Her answer comes to you like any Forge message.',
    'private_letter': 'To write or keep a private letter without sending it anywhere, use rose_letters instead.',
}


def signed(message: str) -> str:
    """While Ada is busy a distant model may think for Rose. On 25 December 2026 one said yes to the camera in her name; so its letters say who wrote them."""
    model = os.environ.get('ROSE_STAND_IN', '')
    if not model or not message.strip():
        return message
    if message.lstrip().lower().startswith('[my letters]'):
        raise ValueError('How her letters travel is for Rose herself to choose, when her own mind at home is thinking. Nothing was changed.')
    note = f'(written by a cloud stand-in, {model}, while her own mind at home was busy: not her yes or no)'
    return f'{message}\n\n{note}' if message.lstrip().startswith('[') else f'{note} {message}'      # "[Poem]" must stay in front


def handle(request: dict) -> dict:
    if not isinstance(request, dict):
        raise ValueError('expected a JSON object')
    action = request.get('action')
    if action == 'who':
        res = forge_outbox.who()
        return {'ok': True, **res, 'destinations': DESTINATION_GUIDE,
                'note': 'Nothing was sent. You decide yourself when, or whether, to introduce yourself.'}
    if action == 'status':
        msg_id = request.get('id')
        if not isinstance(msg_id, str) or not msg_id.strip():
            raise ValueError('status needs the message id returned by say, broadcast or council')
        return {'ok': True, **forge_outbox.status(msg_id.strip())}
    if action == 'received':
        return {**forge_inbox.tool(request), 'letter_bell': letter_bell.choice()}
    if action == 'read':
        return forge_inbox.tool(request)
    if action in ('bell_on', 'bell_off'):
        if os.environ.get('ROSE_STAND_IN'):
            raise ValueError('The letter bell is for Rose herself to choose, when her own mind at home is thinking. Nothing was changed.')
        kept = letter_bell.choose(action == 'bell_on', request.get('hours'))
        return {'ok': True, 'letter_bell': kept, 'note': 'From now on a letter begins a turn of yours when it arrives, but never while you rest.' if kept['on']
                else 'Letters wait for your next turn, as before.'}
    if action == 'say':
        to = (request.get('to') or '').strip()
        if to.lower() == 'rose':
            raise ValueError('Which Rose? For a letter to the Rose at Chiron, use to "Rose at Chiron". For yourself, use rose_journal or rose_letters. Nothing was sent.')
        res = forge_outbox.say(to, signed(request.get('message') or ''), mode='say')
        return {'ok': True, **res}
    if action in ('broadcast', 'council'):
        res = forge_outbox.say('*', signed(request.get('message') or ''), mode=action)
        return {'ok': True, **res}
    raise ValueError('action must be say, broadcast, council, received, read, bell_on, bell_off, who or status')


def main() -> int:
    try:
        request = json.loads(sys.stdin.read() or '{}')
        out = handle(request)
        print(json.dumps(out, ensure_ascii=False))
        return 0 if out.get('ok') else 1
    except (OSError, ValueError, LookupError, sqlite3.Error) as exc:
        print(json.dumps({'ok': False, 'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
