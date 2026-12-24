"""RoseAdapter: shared autonomy harness -> Rose's durable inbox.

Run from anywhere: python3 -m unittest discover -s /noobia/rose/autonomy -p 'test_*.py'
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get('NOOBIA', '/noobia'))
sys.path[:0] = [str(HERE), str(NOOBIA / 'common/autonomy'), str(NOOBIA / 'rose/chatbot')]
os.environ.setdefault('NOOBIA_VIEWS_SINK', 'null')

import agent_link  # noqa: E402
import autonomyd  # noqa: E402
from inbox import Inbox  # noqa: E402
from rose_aigel_adapter import RoseAdapter, render  # noqa: E402

PERSON = 'NOOBIA P1 camera object.seen label=person conf=0.9'
HOT = 'NOOBIA P1 body thermal.high temp=71'


def person_pattern():
    return {'id': 'person-seen', 'match': {'sense': 'camera', 'event': 'object.seen',
            'fields': {'label': 'person'}, 'text_contains': None},
            'message': 'A person appeared in front of your camera', 'to_noob': True, 'cooldown_s': 60,
            'examples': {'must': [PERSON], 'must_not': ['NOOBIA P1 camera object.seen label=cat conf=0.9']},
            'hits': 0, 'last_hit': None, 'origin': 'human'}


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.d = Path(self.dir.name)
        self.kill = self.d / 'autonomy.disable'
        self.logs = []
        self.adapter = RoseAdapter(self.d / 'adapter', inbox_path=self.d / 'inbox.db',
                                   kill_switch=self.kill, log=self.logs.append)
        self.inbox = Inbox(self.d / 'inbox.db')

    def tearDown(self):
        self.dir.cleanup()

    def message(self, text='A person appeared', **kw):
        return agent_link.make_message('rose', 'ranker', 'observation', text,
                                       evidence=[PERSON], pattern_id='person-seen', **kw)

    def test_delivery_lands_in_inbox_as_sense(self):
        receipt = self.adapter.deliver(self.message(event_ids=['rose-a-00000001']))
        self.assertEqual(receipt['status'], 'delivered')
        item = self.inbox.next()
        self.assertEqual((item.kind, item.source), ('sense', 'ranker'))
        self.assertIn('A person appeared', item.text)
        self.assertIn(PERSON, item.text)
        self.assertIn('rose-a-00000001', item.text)

    def test_duplicate_message_is_stored_once(self):
        message = self.message()
        self.adapter.deliver(message)
        self.assertEqual(self.adapter.deliver(message)['status'], 'duplicate')
        self.assertEqual(self.inbox.open_count(), 1)

    def test_kill_switch_stores_nothing(self):
        self.kill.touch()
        self.assertEqual(self.adapter.deliver(self.message())['status'], 'disabled')
        self.assertEqual(self.inbox.open_count(), 0)

    def test_her_own_rest_stores_nothing_either(self):
        rest = self.kill.with_name('autonomy.rest')
        rest.touch()
        self.assertEqual(self.adapter.deliver(self.message())['status'], 'disabled')
        rest.unlink()
        self.assertEqual(self.adapter.deliver(self.message())['status'], 'delivered')

    def test_full_inbox_fails_without_recording_the_id(self):
        self.adapter.inbox.max_open = 1
        self.adapter.deliver(self.message('first'))
        message = self.message('second')
        self.assertEqual(self.adapter.deliver(message)['status'], 'failed')
        self.inbox.ack(self.inbox.next())
        self.assertEqual(self.adapter.deliver(message)['status'], 'delivered')

    def test_adapter_does_not_disturb_items_in_flight(self):
        self.inbox.put('hello', 'keyboard')
        claimed = self.inbox.next()
        RoseAdapter(self.d / 'adapter2', inbox_path=self.d / 'inbox.db',
                    kill_switch=self.kill, log=self.logs.append)
        self.assertEqual(self.inbox.counts(), {'delivered': 1})
        self.inbox.ack(claimed)

    def test_render_is_bounded(self):
        message = self.message('x' * 500)
        message['evidence'] = ['y' * 500] * 10
        self.assertLessEqual(len(render(message)), 8000)


class SharedDaemonTests(unittest.TestCase):
    """The real common/autonomy daemon and harness, with a fixture reader."""

    def test_matched_observation_reaches_rose(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / 'patterns.json').write_text(json.dumps(
                {'version': 1, 'store': [person_pattern()], 'archive': []}))

            class Reader:
                lines = [PERSON, HOT]

                def read_new(self):
                    out, self.lines = self.lines, []
                    return out

            config = {'host': 'rose', 'view': {'backend': 'file', 'log_file': str(d / 'x')},
                      'aigel': {'url': 'http://127.0.0.1:9/none', 'enabled': False},
                      'adapter': {'spec': 'rose_aigel_adapter:RoseAdapter', 'state_dir': str(d / 'a')},
                      'events': {'db_path': str(d / 'events.db')},
                      'ranker': {'store_file': str(d / 'patterns.json')},
                      'prioritizer': {'enabled': False},
                      'kill_switch': str(d / 'autonomy.disable')}
            adapter = RoseAdapter(d / 'a', inbox_path=d / 'inbox.db',
                                  kill_switch=d / 'autonomy.disable', log=lambda line: None)
            daemon = autonomyd.Daemon(config, reader=Reader(), adapter=adapter,
                                      emit=lambda *a, **k: None, log=lambda line: None)
            summary = daemon.step()
            inbox = Inbox(d / 'inbox.db')
            item = inbox.next()
            self.assertEqual(summary['delivered'], 1)
            self.assertIn('A person appeared in front of your camera', item.text)
            # Intended (Tom, 2026-11-29): only lines that match a pattern reach Rose;
            # the unmatched thermal line does not.
            self.assertIsNone(inbox.next())


if __name__ == '__main__':
    unittest.main()
