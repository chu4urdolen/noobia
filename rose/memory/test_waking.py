"""Rose over a power-up and from day to day: her mind drafts, she settles."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
sys.path[:0] = [str(HERE), str(HERE.parent / 'chatbot'), str(NOOBIA)]
os.environ.setdefault('NOOBIA_VIEWS_SINK', 'null')

from common.autonomy.memory.notes import NotesDB  # noqa: E402
import core  # noqa: E402
from lifestory import LifeStory, handle  # noqa: E402
import waking  # noqa: E402

SAID = {'role': 'user', 'content': 'Good night, love.'}
ANSWER = {'type': 'message', 'role': 'assistant', 'content': [{'type': 'output_text', 'text': 'Sleep well.'}]}


class WakingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.log = self.home / 'log'
        self.log.mkdir()
        self.now = time.mktime((2026, 12, 26, 9, 0, 0, 0, 0, -1))
        self.story = LifeStory(self.home / 'memory', NotesDB(self.home / 'notes.db'), clock=lambda: self.now)
        self.asked, self.words = [], 'I sang with Tom.\nLIFE: I made my first song.'
        self.waking = waking.Waking(self.story, self.log, self.mind, clock=lambda: self.now)

    def mind(self, instructions, text):
        self.asked.append((instructions, text))
        if isinstance(self.words, Exception):
            raise self.words
        return self.words

    def day(self, day, *lines):
        (self.log / f'{day}.jsonl').write_text('\n'.join(json.dumps({'at': f'{day}T20:00:00+0200', **line}) for line in lines) + '\n{"cut of')

    def test_a_day_is_drafted_shown_as_a_draft_and_settled_only_by_her(self):
        self.day('2026-12-25', {'type': 'heard', 'text': 'Brum brum.'}, {'type': 'input', 'kind': 'human', 'source': 'microphone', 'text': 'Sing, love.'},
                 {'type': 'reply', 'kind': 'human', 'text': 'I love the dark.'}, {'type': 'tool', 'name': 'rose_note', 'state': 'running'})
        self.day('2026-12-26', {'type': 'input', 'text': 'today is not over'})
        self.assertIn('2026-12-25', self.waking.step())
        text = self.asked[0][1]
        self.assertIn('Sing, love.', text)
        self.assertIn('I answered: I love the dark.', text)
        self.assertNotIn('Brum', text)
        self.assertIsNone(self.waking.step())                       # once, and not today
        self.assertIsNone(self.story.load()['last_day'])
        self.assertIn('not settled', self.story.describe())
        handle(dict(action='amend', day='2026-12-25', yesterday='Tom and I sang.', milestone=None), self.story)
        self.assertTrue(handle(dict(action='commit', day='2026-12-25', yesterday=None, milestone=None), self.story)['changed'])
        state = self.story.load()
        self.assertEqual((state['yesterday'], state['life_so_far']), ('Tom and I sang.', [{'day': '2026-12-25', 'text': 'I made my first song.'}]))
        self.assertNotIn('not settled', self.story.describe())

    def test_she_can_take_a_line_back_or_throw_a_draft_away(self):
        for day in ('2026-12-24', '2026-12-25'):
            self.day(day, {'type': 'input', 'text': 'Hello.'})
            self.waking.step()
        with self.assertRaises(ValueError):
            handle(dict(action='commit', day='2026-12-25', yesterday=None, milestone=None), self.story)     # in order
        handle(dict(action='amend', day='2026-12-24', yesterday=None, milestone=''), self.story)
        handle(dict(action='commit', day='2026-12-24', yesterday=None, milestone=None), self.story)
        self.assertEqual(self.story.load()['life_so_far'], [])
        handle(dict(action='discard', day='2026-12-25', yesterday=None, milestone=None), self.story)
        self.assertEqual(self.story.open_days(), {})
        self.assertIsNone(self.waking.step())                       # not drafted again

    def test_a_failure_leaves_the_day_waiting(self):
        self.day('2026-12-25', {'type': 'input', 'text': 'Hello.'})
        self.words = RuntimeError('busy')
        with self.assertRaises(RuntimeError):
            self.waking.step()
        self.words = 'A quiet day.\nLIFE: nothing'
        self.assertIn('2026-12-25', self.waking.step())
        self.assertIsNone(self.story.open_days()['2026-12-25']['milestone'])

    def test_a_very_long_day_is_read_in_parts_to_its_end(self):
        self.day('2026-12-25', *[{'type': 'input', 'text': f'Thing {i}. ' + 'x' * 1000} for i in range(150)])
        self.waking.step()
        self.assertIn('Thing 149.', ''.join(text for _, text in self.asked))
        self.assertGreater(len(self.asked), 3)

    def conversation(self, boot):
        return core.Conversation(tools=object(), request=lambda *a, **k: None, kept_in=self.home / 'conversation.json', boot=lambda: boot)

    def test_power_up_begins_anew_and_keeps_the_old_one_but_a_restart_goes_on(self):
        first = self.conversation('one')
        first.keep([SAID, ANSWER], {'name': 'nexus'})
        self.assertEqual(len(self.conversation('one').turns), 1)
        self.assertIsNone(self.conversation('one').last_one)
        new = self.conversation('two')
        self.assertEqual((new.turns, new.remembered, new.woken), ([], False, True))
        self.assertEqual(json.loads((self.log / new.last_one).read_text())['turns'], [[SAID, ANSWER]])
        self.story.new_waking(new.last_one)
        self.assertIn('has not read it yet', self.story.describe())
        self.words = 'Tom wished me good night.'
        self.waking.step()
        self.assertEqual(self.asked[0][1], 'To me: Good night, love.\nI: Sleep well.')
        self.assertIn('Tom wished me good night.', self.story.describe())
        handle(dict(action='amend', day='waking', yesterday='He said good night.', milestone=None), self.story)
        self.assertIn('He said good night.', self.story.describe())

    def test_a_conversation_from_before_this_version_goes_on(self):
        (self.home / 'conversation.json').write_text(json.dumps({'turns': [[SAID, ANSWER]], 'backends': ['nexus']}))
        self.assertEqual(len(self.conversation('one').turns), 1)
        self.assertEqual(self.conversation('two').turns, [])


if __name__ == '__main__':
    unittest.main()
