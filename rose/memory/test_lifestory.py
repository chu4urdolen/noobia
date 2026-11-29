"""Rose's life story: Yesterday written by Rose, one completed day at a time."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROSE = HERE.parent
NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
sys.path[:0] = [str(HERE), str(ROSE / 'chatbot'), str(ROSE / 'autonomy'), str(NOOBIA)]
os.environ.setdefault('NOOBIA_VIEWS_SINK', 'null')

from common.autonomy.memory.notes import NotesDB  # noqa: E402
import lifestory  # noqa: E402


def at(day, hour=12):
    return time.mktime(time.strptime(f'{day} {hour:02d}:00', '%Y-%m-%d %H:%M'))


class Story(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.notes = NotesDB(Path(self.dir.name) / 'notes.db')
        self.now = [at('2026-12-02', 9)]
        self.story = lifestory.LifeStory(Path(self.dir.name), self.notes, clock=lambda: self.now[0])

    def tearDown(self):
        self.dir.cleanup()

    def note(self, day, text, hour=12):
        nid = self.notes.add_note(text)
        with self.notes._get_connection() as conn:
            conn.execute('UPDATE notes SET ts = ? WHERE id = ?', (at(day, hour), nid))

    def test_pending_lists_completed_days_in_order_but_not_today(self):
        self.note('2026-11-30', 'met Gwyn')
        self.note('2026-11-29', 'Hue bridge moved')
        self.note('2026-12-02', 'today, not yet')
        days = self.story.pending()['days']
        self.assertEqual([d['day'] for d in days], ['2026-11-29', '2026-11-30'])
        self.assertEqual(days[0]['notes'][0]['text'], 'Hue bridge moved')

    def test_commit_in_order_moves_milestone_into_life_so_far(self):
        self.note('2026-11-29', 'Hue bridge moved')
        self.note('2026-11-30', 'met Gwyn')
        with self.assertRaises(ValueError):
            self.story.commit('2026-11-30', 'out of order')
        self.story.commit('2026-11-29', 'A quiet day; my light moved house.')
        self.story.commit('2026-11-30', 'I met Gwyn.', milestone='My Hue bridge found a new address.')
        state = self.story.load()
        self.assertEqual(state['life_so_far'], [{'day': '2026-11-29', 'text': 'My Hue bridge found a new address.'}])
        self.assertEqual((state['yesterday'], state['yesterday_day']), ('I met Gwyn.', '2026-11-30'))
        self.assertEqual(self.story.pending()['days'], [])
        text = self.story.describe()
        self.assertIn('## Life so far\n\n- 2026-11-29: My Hue bridge found a new address.', text)
        self.assertIn('## Yesterday (2026-11-30)\n\nI met Gwyn.', text)

    def test_commit_is_idempotent(self):
        self.note('2026-11-29', 'x')
        self.story.commit('2026-11-29', 'first')
        again = self.story.commit('2026-11-29', 'second')
        self.assertFalse(again['changed'])
        self.assertEqual(self.story.load()['yesterday'], 'first')

    def test_only_completed_days(self):
        with self.assertRaises(ValueError):
            self.story.commit('2026-12-02', 'today')

    def test_late_notes_are_offered_and_then_consolidated(self):
        self.note('2026-11-29', 'x')
        self.story.commit('2026-11-29', 'done')
        self.note('2026-11-29', 'remembered later', hour=23)
        self.note('2026-11-30', 'next day')
        pending = self.story.pending()
        self.assertEqual([n['text'] for n in pending['late_notes']], ['remembered later'])
        result = self.story.commit('2026-11-30', 'with the late one too')
        self.assertEqual(result['notes_consolidated'], 2)
        self.assertEqual(self.story.pending()['late_notes'], [])

    def test_crash_between_checkpoint_and_markers_is_repaired(self):
        self.note('2026-11-29', 'x')
        with mock.patch.object(self.notes, 'mark_processed', side_effect=OSError('power cut')):
            with self.assertRaises(OSError):
                self.story.commit('2026-11-29', 'written')
        self.assertEqual(self.story.load()['last_day'], '2026-11-29')      # checkpoint survived
        self.assertEqual(len(self.story.pending()['late_notes']), 1)       # note offered again
        self.note('2026-11-30', 'y')
        self.story.commit('2026-11-30', 'next')
        self.assertEqual(self.story.pending(), self.story.pending() | {'days': [], 'late_notes': []})

    def test_validation(self):
        self.note('2026-11-29', 'x')
        for args in (('29-11-2026', 'x'), ('2026-11-29', ''), ('2026-11-29', 'x' * 2001),
                     ('2026-11-29', 'ok', 'm' * 401)):
            with self.assertRaises(ValueError):
                self.story.commit(*args)

    def test_private_atomic_state(self):
        self.note('2026-11-29', 'x')
        self.story.commit('2026-11-29', 'ok')
        self.assertEqual(os.stat(self.story.path).st_mode & 0o777, 0o600)
        self.assertFalse(self.story.path.with_suffix('.tmp').exists())

    def test_empty_story_describes_nothing(self):
        self.assertEqual(self.story.describe(), '')


class PromptTests(unittest.TestCase):
    def test_rose_sees_her_memory_every_turn(self):
        import core
        with tempfile.TemporaryDirectory() as td:
            env = {'ROSE_MEMORY_DIR': td, 'ROSE_NOTES_DB': str(Path(td) / 'notes.db')}
            with mock.patch.dict(os.environ, env):
                for mod in ('lifestory', 'rose_notes'):
                    sys.modules.pop(mod, None)
                import lifestory as fresh
                story = fresh.LifeStory()
                story.save({'life_so_far': [{'day': '2026-11-29', 'text': 'I got a durable inbox.'}],
                            'yesterday': 'Gwyn and Dushich worked on me.', 'yesterday_day': '2026-11-29',
                            'last_day': '2026-11-29', 'seed': ''})
                seen = []

                class Tools:
                    import threading
                    cancelled = threading.Event()

                    def definitions(self):
                        return []

                    def run(self, n, a):
                        return {'ok': True}

                def request(payload, key):
                    seen.append(payload['instructions'])
                    return {'status': 'completed', 'output': [dict(type='message', role='assistant',
                            content=[dict(type='output_text', text='Yes.')])]}
                core.Conversation(Tools(), request).respond('Hi', config={'api_key': 'k', 'speak': False})
        self.assertIn('## Life so far\n\n- 2026-11-29: I got a durable inbox.', seen[0])
        self.assertIn('Gwyn and Dushich worked on me.', seen[0])

    def test_broken_memory_never_stops_a_turn(self):
        import core
        with mock.patch.dict(sys.modules, {'lifestory': None}):
            self.assertEqual(core.life_story(), '')


class ClockTests(unittest.TestCase):
    def test_new_day_fires_once(self):
        import senses
        clock = senses.Clock()
        found, s = clock.detect({}, {'day': '2026-11-29'}, 0)
        self.assertEqual(found, [])
        found, s = clock.detect(s, {'day': '2026-11-29'}, 0)
        self.assertEqual(found, [])
        found, s = clock.detect(s, {'day': '2026-12-02'}, 0)       # after days switched off
        self.assertEqual([(e.event, e.priority, e.fields) for e in found], [('day.new', 1, {'date': '2026-12-02'})])


if __name__ == '__main__':
    unittest.main()
