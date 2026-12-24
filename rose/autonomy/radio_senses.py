#!/usr/bin/env python3
"""Rose's radio senses on Syra: GNSS, the Bluetooth air (Ubertooth) and the Wi-Fi air (spare adapter).

    rose-radio-senses --once --dry-run     # one pass: what each receiver hears, nothing emitted or saved
    rose-radio-senses                      # loop until SIGTERM

A process of its own: the Ubertooth listens for ten seconds at a time and must not hold up her body senses. Only levels and changes leave it
(common/autonomy/senses/air.py, gnss.py): no position, no address, no name. A receiver that fails several times in a row is told
once as `radio receiver.silent`, because a hung antenna otherwise looks exactly like a quiet evening (2026-12-24). How many times is Rose's own
rule (Lynx, Council #6): {"misses": 3} in ~/.config/rose-chat/radio.json, read anew every time; without the file it is 3.
"""
import argparse
import json
import os
from pathlib import Path
import sys

NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
for extra in (NOOBIA, NOOBIA / 'common/autonomy'):
    if str(extra) not in sys.path:
        sys.path.append(str(extra))        # append: common/autonomy also has something called senses
os.environ.setdefault('NOOBIA_SENSES_STATE_DIR', str(Path.home() / '.local/state/rose-senses'))

from common.autonomy.senses.air import ble_air, wifi_air  # noqa: E402
from common.autonomy.senses.gnss import GnssSense  # noqa: E402
from common.autonomy.sensekit.kit import Event, Sense, load_state, save_state, state_path  # noqa: E402
from common.autonomy.sensekit.loop import SenseScheduler  # noqa: E402

sys.path.append(str(Path(__file__).resolve().parent))
import sense_choice  # noqa: E402

RULE = Path.home() / '.config/rose-chat/radio.json'


def misses(path=None):
    try:
        chosen = json.loads((path or RULE).read_text())['misses']
        return chosen if type(chosen) is int and chosen >= 1 else 3
    except (OSError, ValueError, KeyError, TypeError):
        return 3


RECEIVERS = {'satellite receiver': (GnssSense, 60), 'Ubertooth': (ble_air, 300),
             'Wi-Fi antenna': (lambda: wifi_air('2357:0141'), 300)}


class Receivers(Sense):
    """Which receivers have stopped answering. note() counts, detect() tells a change once."""
    name = 'radio'

    def __init__(self, rule=misses):
        self.failed, self.rule = {}, rule

    def note(self, receiver, ok):
        self.failed[receiver] = 0 if ok else self.failed.get(receiver, 0) + 1

    def forget(self, receiver):
        """She closed it: neither its silence nor its return is told later."""
        self.failed.pop(receiver, None)
        path = state_path(self.name, None)
        saved = load_state(path)
        if receiver in saved.get('silent', []):
            save_state(path, {**saved, 'silent': [r for r in saved['silent'] if r != receiver]})

    def observe(self):
        return {'failed': dict(self.failed)}

    def detect(self, prev, obs, now):
        silent, events, limit = set(prev.get('silent', [])), [], self.rule()
        for receiver, count in obs['failed'].items():
            if count >= limit and receiver not in silent:
                silent.add(receiver)
                events.append(Event('receiver.silent', {'receiver': receiver}, f'The {receiver} does not answer', priority=1))
            elif count == 0 and receiver in silent:
                silent.remove(receiver)
                events.append(Event('receiver.back', {'receiver': receiver}, f'The {receiver} answers again', priority=1))
        return events, {'silent': sorted(silent)}


def listen(receiver, sense, health, sense_mod):
    result, _ = sense.run(sense_mod=sense_mod)
    health.note(receiver, result['ok'])
    if not result['ok']:
        print(json.dumps({'receiver': receiver, 'error': result['error']}), flush=True)
    health.run(sense_mod=sense_mod)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    if args.once or args.dry_run:
        good, gate = True, sense_choice.Gate()
        for receiver, (make, _) in RECEIVERS.items():
            if not gate.open(receiver):
                print(receiver, 'closed by Rose')
                continue
            try:
                print(receiver, json.dumps(make().observe()))
            except Exception as error:
                good = False
                print(receiver, 'ERROR', error)
        return 0 if good else 1
    import sense as sense_mod  # common/autonomy/sense.py: journald, ident noobia-sense
    health, scheduler, gate = Receivers(), SenseScheduler(), sense_choice.Gate()
    for receiver, (make, interval) in RECEIVERS.items():
        sense = make()
        forget = sense_choice.forgetting(sense)
        scheduler.register(receiver, gate.watched(receiver, lambda r=receiver, s=sense: listen(r, s, health, sense_mod),
                                                  lambda r=receiver, f=forget: (f(), health.forget(r))), interval)
    scheduler.run_forever()
    return 0


if __name__ == '__main__':
    sys.exit(main())
