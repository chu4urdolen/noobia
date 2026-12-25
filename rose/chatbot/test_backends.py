"""R05: ordered inference backends (Nexus first, OpenAI fallback), portable history,
waiting instead of failing when no backend answers."""
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

import core
from core import BackendUnavailable, Conversation, backends, portable
from inbox import Inbox
import server

NEXUS = {'name': 'nexus', 'url': 'http://192.168.100.106:8080/v1/responses', 'model': 'qwen3.8-27b',
         'key': 'nexus-key', 'timeout': 300, 'health': 'http://192.168.100.106:8080/health'}
CONFIG = {'api_key': 'openai-key', 'backends': [NEXUS, {'name': 'openai', 'model': 'gpt-5.4-mini'}]}


class Tools:
    def __init__(self):
        self.cancelled = threading.Event()
        self.calls = []

    def definitions(self):
        return []

    def run(self, name, args):
        self.calls.append(name)
        return {'ok': True}


def message(text):
    return {'status': 'completed', 'output': [dict(type='message', role='assistant',
            content=[dict(type='output_text', text=text)])]}


def tool_call():
    return {'status': 'completed', 'output': [dict(type='reasoning', id='r1', encrypted_content='secret'),
            dict(type='function_call', name='rose_hue_strip', call_id='c1', arguments='{"action":"status"}')]}


class Recorder:
    """Fake request: answers per backend url, records (url, model, timeout)."""

    def __init__(self, answers):
        self.answers, self.seen = answers, []

    def __call__(self, payload, key, url=core.OPENAI_URL, timeout=90):
        self.seen.append((url, payload['model'], timeout, payload['input']))
        answer = self.answers[url].pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def chat(recorder, healthy=lambda b: True):
    c = Conversation(Tools(), recorder)
    c.health = healthy
    return c


class BackendListTests(unittest.TestCase):
    def test_without_a_list_it_is_the_old_openai_setup(self):
        self.assertEqual(backends({'api_key': 'k', 'model': 'm'}),
                         [dict(name='openai', url=core.OPENAI_URL, model='m', key='k', timeout=90.0, health=None)])

    def test_key_file_and_openai_default_key(self):
        with tempfile.TemporaryDirectory() as td:
            key = Path(td) / 'nexus.key'
            key.write_text('from-file\n')
            found = backends({'api_key': 'ok', 'backends': [
                {'name': 'nexus', 'url': 'http://n/v1/responses', 'model': 'q', 'key_file': str(key)},
                {'name': 'openai'}, {'name': 'other', 'url': 'http://o', 'key_file': '/missing'}]})
        self.assertEqual([b['key'] for b in found], ['from-file', 'ok', None])


class FallbackTests(unittest.TestCase):
    def test_nexus_first_with_its_model_and_timeout(self):
        r = Recorder({NEXUS['url']: [message('From Nexus.')]})
        c = chat(r)
        self.assertEqual(c.respond('Hi', config=CONFIG), 'From Nexus.')
        self.assertEqual(r.seen[0][:3], (NEXUS['url'], 'qwen3.8-27b', 45.0))

    def test_unhealthy_nexus_is_skipped(self):
        r = Recorder({core.OPENAI_URL: [message('From OpenAI.')]})
        c = chat(r, healthy=lambda b: b['name'] != 'nexus')
        self.assertEqual(c.respond('Hi', config=CONFIG), 'From OpenAI.')
        self.assertEqual(r.seen[0][1], 'gpt-5.4-mini')

    def test_unreachable_before_any_tool_falls_back(self):
        r = Recorder({NEXUS['url']: [BackendUnavailable('down')], core.OPENAI_URL: [message('Fallback.')]})
        self.assertEqual(chat(r).respond('Hi', config=CONFIG), 'Fallback.')

    def test_never_switch_backend_after_a_tool_ran(self):
        r = Recorder({NEXUS['url']: [tool_call(), BackendUnavailable('timed out')],
                      core.OPENAI_URL: [message('must not be used')]})
        c = chat(r)
        with self.assertRaises(BackendUnavailable) as caught:
            c.respond('Is the light on?', config=CONFIG)
        self.assertTrue(caught.exception.acted)
        self.assertEqual(c.tools.calls, ['rose_hue_strip'])
        self.assertEqual(len(r.answers[core.OPENAI_URL]), 1)

    def test_her_tools_know_when_a_stand_in_thinks(self):
        r = Recorder({core.OPENAI_URL: [message('hi')], NEXUS['url']: [BackendUnavailable('busy'), message('hi')]})
        c = chat(r)
        c.respond('one', config=dict(CONFIG, speak=False))
        self.assertEqual(c.tools.stand_in, 'gpt-5.4-mini')
        c.respond('two', config=dict(CONFIG, speak=False))
        self.assertEqual(c.tools.stand_in, '')
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, ROSE_STAND_IN='left from outside'):
            (Path(td) / 'who.sh').write_text('echo "[$ROSE_STAND_IN]"\n')
            (Path(td) / 'who.json').write_text(json.dumps({'parameters': {'type': 'object', 'properties': {}, 'required': []}}))
            tools = core.Tools(Path(td))
            self.assertEqual(tools.run('who', {})['output'], '[]\n')
            tools.stand_in = 'gpt-5.4-mini'
            self.assertEqual(tools.run('who', {})['output'], '[gpt-5.4-mini]\n')

    def test_nothing_available(self):
        r = Recorder({NEXUS['url']: [BackendUnavailable('down')], core.OPENAI_URL: [BackendUnavailable('down')]})
        with self.assertRaises(BackendUnavailable) as caught:
            chat(r).respond('Hi', config=CONFIG)
        self.assertFalse(caught.exception.acted)
        self.assertIn('No inference backend', str(caught.exception))

    def test_reply_names_the_backend(self):
        events = []
        r = Recorder({NEXUS['url']: [message('Hi.')]})
        c = Conversation(Tools(), r, emit=events.append)
        c.health = lambda b: True
        c.respond('Hi', config=CONFIG)
        reply = next(e for e in events if e['type'] == 'reply')
        self.assertEqual((reply['backend'], reply['model']), ('nexus', 'qwen3.8-27b'))


class HistoryTests(unittest.TestCase):
    def test_portable_keeps_only_words(self):
        turn = [{'role': 'user', 'content': 'light?'}] + tool_call()['output'] + [
            dict(type='function_call_output', call_id='c1', output='{}')] + message('It is on.')['output']
        self.assertEqual(portable(turn), [{'role': 'user', 'content': 'light?'},
                                          {'role': 'assistant', 'content': 'It is on.'}])

    def test_other_backends_turns_are_reduced(self):
        r = Recorder({core.OPENAI_URL: [tool_call(), message('It is on.')], NEXUS['url']: [message('Yes.')]})
        c = chat(r, healthy=lambda b: b['name'] == 'openai')
        c.respond('Is the light on?', config=CONFIG)                  # on OpenAI, with a tool
        c.health = lambda b: True
        c.respond('Thanks', config=CONFIG)                            # on Nexus
        nexus_input = r.seen[-1][3]
        self.assertNotIn('reasoning', [i.get('type') for i in nexus_input])
        self.assertNotIn('function_call', [i.get('type') for i in nexus_input])
        self.assertEqual(nexus_input[:2], [{'role': 'user', 'content': 'Is the light on?'},
                                           {'role': 'assistant', 'content': 'It is on.'}])

    def test_same_backend_keeps_full_history(self):
        r = Recorder({NEXUS['url']: [tool_call(), message('On.'), message('Yes.')]})
        c = chat(r)
        c.respond('light?', config=CONFIG)
        c.respond('sure?', config=CONFIG)
        self.assertIn('reasoning', [i.get('type') for i in r.seen[-1][3]])

    def test_clear(self):
        r = Recorder({NEXUS['url']: [message('Hi.')]})
        c = chat(r)
        c.respond('Hi', config=CONFIG)
        c.clear()
        self.assertEqual((c.turns, c.turn_backends), ([], []))


class Unavailable:
    def __init__(self, acted):
        self.tools = Tools()
        self.acted = acted
        self.seen = []

    def respond(self, text, source, **kw):
        self.seen.append(kw)
        exc = BackendUnavailable('No inference backend is available')
        exc.acted = self.acted
        raise exc


class ServerWaitTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.inbox = Inbox(Path(self.dir.name) / 'inbox.db')
        patcher = mock.patch.object(server, 'AUTONOMY_STOP', Path(self.dir.name) / 'off')
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.dir.cleanup()

    def test_no_backend_means_wait_without_using_up_attempts(self):
        app = server.App(inbox=self.inbox, conversation=Unavailable(acted=False), start_threads=False)
        app.submit('hello', 'keyboard')
        for _ in range(5):
            app.retry_at.clear()
            app.process_one()
        self.assertEqual(self.inbox.counts(), {'captured': 1})      # never 'failed'
        item = self.inbox.next()
        self.assertEqual(item.attempts, 1)

    def test_after_a_tool_it_counts_and_the_retry_is_warned(self):
        chat = Unavailable(acted=True)
        app = server.App(inbox=self.inbox, conversation=chat, start_threads=False)
        app.submit('light on', 'keyboard')
        app.process_one()
        app.retry_at.clear()
        app.process_one()
        self.assertFalse(chat.seen[0]['redelivered'])
        self.assertTrue(chat.seen[1]['redelivered'])                  # second attempt is warned


if __name__ == '__main__':
    unittest.main()
