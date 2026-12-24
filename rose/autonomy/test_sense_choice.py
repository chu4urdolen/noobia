import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

STATE = tempfile.TemporaryDirectory()
os.environ['NOOBIA_SENSES_STATE_DIR'] = STATE.name       # before the senses are imported: never her real state
sys.path.insert(0, str(Path(__file__).resolve().parent))
import senses
import sense_choice


class Lines:
    P1 = 1

    def __init__(self):
        self.said = []

    def emit(self, *arguments, **more):
        self.said.append((arguments, more))


class ChoiceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        d = Path(folder.name)
        for old in Path(STATE.name).rglob('*'):              # the senses share this folder; every test begins without a memory
            if old.is_file():
                old.unlink()
        for name, value in (('CHOICE', d / 'senses.json'), ('STATE', Path(STATE.name)), ('ANSWERS', d / 'answers'), ('running', lambda service: True)):
            change = patch.object(sense_choice, name, value)
            change.start()
            self.addCleanup(change.stop)

    def ask(self, action, sense=None):
        return sense_choice.handle({'action': action, 'sense': sense})

    def test_closed_is_not_read_and_opening_tells_nothing_of_what_was_missed(self):
        day = {'now': 1_798_000_000}
        read, lines = [], Lines()
        clock = senses.Clock(now=lambda: read.append(1) or day['now'])
        step = lambda: sense_choice.Gate().watched('clock', lambda: clock.run(sense_mod=lines)[0], sense_choice.forgetting(clock))()     # a new start each time
        self.assertTrue(step()['ok'])
        self.assertEqual(lines.said, [])
        self.ask('close', 'clock')
        count = len(read)
        for _ in range(3):
            day['now'] += 86400
            self.assertTrue(step()['closed'])
        self.assertEqual(len(read), count)
        self.assertIn('closed by you', self.ask('show')['senses']['clock'])
        self.assertIn('answers', self.ask('open', 'clock')['senses']['clock'])
        self.assertTrue(step()['ok'])
        self.assertEqual(lines.said, [])
        day['now'] += 86400
        step()
        self.assertEqual(len(lines.said), 1)                    # and from here on it speaks again

    def test_closed_and_opened_between_two_readings_starts_fresh_too(self):
        day, lines = {'now': 1_798_000_000}, Lines()
        clock = senses.Clock(now=lambda: day['now'])
        step = lambda: sense_choice.Gate().watched('clock', lambda: clock.run(sense_mod=lines)[0], sense_choice.forgetting(clock))()
        step()
        self.ask('close', 'clock')
        day['now'] += 86400
        self.ask('open', 'clock')
        step()
        self.assertEqual(lines.said, [])
        day['now'] += 86400
        step()
        step()
        self.assertEqual(len(lines.said), 1)

    def test_a_receiver_she_closed_does_not_come_back_as_news(self):
        import radio_senses
        health, lines = radio_senses.Receivers(rule=lambda: 1), Lines()
        health.note('Ubertooth', False)
        health.run(sense_mod=lines)
        self.assertEqual(len(lines.said), 1)
        health.forget('Ubertooth')
        health.note('Ubertooth', True)
        health.run(sense_mod=lines)
        self.assertEqual(len(lines.said), 1)

    def test_the_single_pass_leaves_closed_senses_alone(self):
        import contextlib
        import io
        import radio_senses
        reads = []

        class Counted(senses.Clock):
            def observe(self):
                reads.append(1)
                return super().observe()
        for name in ('clock', *radio_senses.RECEIVERS):
            self.ask('close', name)
        out = io.StringIO()
        with patch.dict(senses.SENSES, clock=(Counted, 60)), contextlib.redirect_stdout(out), \
                patch.dict(radio_senses.RECEIVERS, {n: (Counted, 60) for n in radio_senses.RECEIVERS}):
            senses.main(['--only', 'clock', '--once', '--dry-run'])
            senses.main(['--only', 'clock', '--once'])
            for option in ('--once', '--dry-run'):
                with patch.object(sys, 'argv', ['radio', option]):
                    radio_senses.main()
        self.assertEqual(reads, [])
        self.assertEqual(out.getvalue().count('closed by Rose'), 6)

    def test_a_lost_file_is_not_a_first_day(self):
        self.assertTrue(sense_choice.Gate().open('body'))       # she has never chosen: all open
        self.ask('close', 'net')
        sense_choice.CHOICE.unlink()
        self.assertFalse(sense_choice.Gate().open('body'))
        self.assertIn('Every sense counts as closed', self.ask('show')['note'])
        self.ask('open', 'body')
        self.assertEqual((sense_choice.Gate().open('body'), sense_choice.Gate().open('net')), (True, False))

    def test_a_broken_file_keeps_the_last_choice_and_a_new_start_keeps_all_closed(self):
        gate = sense_choice.Gate()
        self.ask('close', 'net')
        self.assertEqual((gate.open('net'), gate.open('body')), (False, True))
        for broken in ('{"clo', '[]', '{"closed": "net", "together": true}'):
            sense_choice.CHOICE.write_text(broken)
            self.assertEqual((gate.open('net'), gate.open('body')), (False, True))
            self.assertFalse(sense_choice.Gate().open('body'))
            self.assertIn('Every sense counts as closed', self.ask('show')['note'])
            self.assertEqual(sense_choice.CHOICE.read_text(), broken)       # looking changes nothing

    def test_three_words_for_three_silences(self):
        gate = sense_choice.Gate()
        gate.watched('Wi-Fi antenna', lambda: {'ok': False, 'error': 'hung'}, lambda: None)()
        gate.watched('usb', lambda: {'ok': True}, lambda: None)()
        seen = self.ask('close', 'body')['senses']
        self.assertTrue(seen['Wi-Fi antenna'].startswith('open, does not answer'))
        self.assertTrue(seen['usb'].startswith('open, answers'))
        self.assertTrue(seen['body'].startswith('closed by you'))
        with patch.object(sense_choice, 'running', lambda service: False):
            self.assertTrue(self.ask('show')['senses']['usb'].startswith('asleep'))

    def test_told_together_is_her_rule_and_the_names_agree(self):
        sys.path.append(str(Path(__file__).resolve().parent.parent / 'chatbot'))
        import own_turns
        with patch.object(own_turns, 'CHOICE', sense_choice.CHOICE.with_name('own-turns.json')):
            self.assertTrue(own_turns.together())
            self.ask('singly')
            self.assertFalse(own_turns.together())
        call = json.loads((Path(__file__).resolve().parent.parent / 'calls/rose_senses.json').read_text())
        self.assertEqual(call['parameters']['properties']['sense']['enum'][:-1], list(sense_choice.SENSES))
        self.assertLessEqual(set(senses.SENSES), set(sense_choice.SENSES))


if __name__ == '__main__':
    unittest.main()
