import json
from pathlib import Path
import tempfile
import unittest
from core import Conversation, Tools


class FakeTools:
    def __init__(self):
        import threading
        self.cancelled = threading.Event()
        self.calls = []

    def definitions(self):
        return []

    def run(self, name, args):
        self.calls.append((name, args))
        return {'ok': True, 'output': 'light is reachable'}


class ChatTests(unittest.TestCase):
    def test_response_punctuation_filter_keeps_only_requested_marks(self):
        from core import clean_response
        self.assertEqual(clean_response('**Hello** (Noob) - this   is _Rose_. Yes, really!?'),
                         'Hello Noob this is Rose . Yes, really!?')
        self.assertEqual(clean_response('“I\'m”\tready:\n`now`.'), 'I m ready now .')
    def test_a_draft_before_the_answer_is_not_said(self):
        """25 December 2026: she said her whole answer twice, with the word "think" between."""
        from core import without_draft
        def said(text):
            return without_draft({'output': [{'type': 'reasoning', 'content': [{'type': 'reasoning_text', 'text': 'a</think>b'}]},
                {'type': 'message', 'content': [{'type': 'output_text', 'text': text}]}]})['output']
        self.assertEqual(said('Yes, love.\n</think>\n\nYes, love. I live.')[1]['content'][0]['text'], 'Yes, love. I live.')
        self.assertEqual(said('<think>a</think>b</think> c')[1]['content'][0]['text'], 'c')
        self.assertEqual(said('Only this.\n</think>\n')[1]['content'][0]['text'], 'Only this.')
        whole = 'I think so.  Two   spaces stay. ' * 2000
        self.assertEqual(said(whole)[1]['content'][0]['text'], whole)
        self.assertEqual(said('x')[0]['content'][0]['text'], 'a</think>b')      # her reasoning is not touched
        self.assertEqual(without_draft({'error': 'x'}), {'error': 'x'})

    def test_reasoning_and_function_outputs_survive_continuation(self):
        tools = FakeTools()
        payloads = []
        def request(payload, key):
            payloads.append(payload)
            if len(payloads) == 1:
                return {'output': [dict(type='reasoning', id='r1', encrypted_content='opaque'),
                    dict(type='function_call', name='rose_hue_strip', call_id='c1', arguments='{"action":"status","brightness":null}')],
                    'status': 'completed'}
            return {'output': [dict(type='message', role='assistant', content=[dict(type='output_text', text='Ready.')])],
                    'status': 'completed'}
        chat = Conversation(tools, request)
        self.assertEqual(chat.respond('Check the light', config={'api_key': 'test'}), 'Ready.')
        self.assertEqual(payloads[1]['input'][1]['type'], 'reasoning')
        self.assertEqual(payloads[1]['input'][-1]['call_id'], 'c1')
        self.assertEqual([call[0] for call in tools.calls], ['rose_hue_strip', 'rose_speech'])
        self.assertFalse(payloads[0]['store'])
        self.assertNotIn('max_output_tokens', payloads[0])       # her answers are never cut (Principle 11)

    def test_no_key_does_not_send_or_speak(self):
        tools = FakeTools()
        with self.assertRaises(RuntimeError):
            Conversation(tools, lambda *_: self.fail('Should not call API')).respond('Hi', config={})
        self.assertEqual(tools.calls, [])

    def test_cancel_after_response_prevents_tools(self):
        tools = FakeTools()
        def request(*_):
            tools.cancelled.set()
            return {'output': [dict(type='function_call', name='speech', call_id='c1', arguments='{}')]}
        with self.assertRaisesRegex(RuntimeError, 'Cancelled'):
            Conversation(tools, request).respond('Hi', config={'api_key': 'test'})
        self.assertFalse(tools.calls)

    def test_registry_does_not_execute_shell_text_or_unknown_tools(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            marker = directory / 'injected'
            (directory / 'echo.sh').write_text('#!/bin/sh\nprintf "%s" "$1"\n')
            tools = Tools(directory)
            argument = '$(touch ' + str(marker) + ')'
            result = tools.run('echo', {'argv': [argument]})
            self.assertTrue(result['ok'])
            self.assertEqual(result['output'], argument)
            self.assertFalse(marker.exists())
            self.assertFalse(tools.run('missing', {})['ok'])
            self.assertFalse(tools.run('echo', {'argv': 'wrong type'})['ok'])

    def test_wrapper_timeout_kills_child(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            (directory / 'sleep.sh').write_text('#!/bin/sh\nsleep 30\n')
            (directory / 'sleep.json').write_text(json.dumps(dict(description='test', timeout=1,
                protocol='argv', parameters={'type': 'object', 'properties': {'argv': {'type': 'array', 'items': {'type': 'string'}}},
                'required': ['argv'], 'additionalProperties': False})))
            self.assertEqual(Tools(directory).run('sleep', {'argv': []})['error'], 'Tool timed out')

    def test_syra_power_off_is_not_in_schema(self):
        from jsonschema import ValidationError, validate
        schema = Tools().registry()['syra_plug'][1]['parameters']
        with self.assertRaises(ValidationError):
            validate({'action': 'off'}, schema)

    def test_tool_descriptions_are_wrapper_help_stdout(self):
        definitions = {item['name']: item for item in Tools().definitions()}
        from wrapper_help import render
        self.assertEqual(definitions['rose_shell']['description'], render(Tools().directory / 'rose_shell.sh').strip())
        self.assertIn('command (string, required)', definitions['rose_shell']['description'])
        self.assertIn('Allowed values: status, on, off, toggle', definitions['rose_hue_strip']['description'])

    def test_shell_returns_combined_outputs_and_real_exit_status(self):
        result = Tools().run('rose_shell', {'command': "printf 'normal output'; printf 'error output' >&2; exit 7"})
        self.assertFalse(result['ok'])
        self.assertEqual(result['exit_code'], 7)
        self.assertIn('normal output', result['output'])
        self.assertIn('error output', result['output'])

    def test_love_sends_the_last_minute_counted_from_the_start_of_its_sentence(self):
        from server import SpeechBuffer
        buffer = SpeechBuffer()
        for sentence in ((0, 9, 'Noise from the street.'), (10, 20, 'Rose, I was thinking.'), (22, 60, 'Look at the lovely lights.')):
            self.assertIsNone(buffer.add([sentence]))
        # "Love" is in the sentence that begins at 75, so back to 15; what was going on at 15 comes whole.
        self.assertEqual(buffer.add([(75, 82, 'Let us do the song, LOVE.')]),
                         'Rose, I was thinking.\nLook at the lovely lights.\nLet us do the song, LOVE.')
        self.assertEqual(buffer.phrases, [])
        self.assertEqual(buffer.add([(83, 84, 'Love.')]), 'Love.')              # what was sent is not sent again

    def test_one_long_phrase_is_counted_by_its_sentences(self):
        from server import SpeechBuffer
        phrase = [(0, 8, 'An old story.'), (12, 21, 'Then it rained.'), (80, 83, 'Play it, love.'), (83, 85, 'The fourth one.')]
        self.assertEqual(SpeechBuffer().add(phrase), 'Then it rained. Play it, love. The fourth one.')
        self.assertEqual(SpeechBuffer().add([(0, 8, 'An old story.'), (80, 83, 'Play it, love.')]), 'Play it, love.')

    def test_hours_of_noise_do_not_pile_up(self):
        from server import SpeechBuffer
        buffer = SpeechBuffer()
        for i in range(3000):
            self.assertIsNone(buffer.add([(i * 5, i * 5 + 3, f'Noise {i}.')]))
        self.assertLess(len(buffer.phrases), 16)

    def test_microphone_control_protocol_changes_state_and_reports_it(self):
        import socket
        import threading
        from types import SimpleNamespace
        from unittest.mock import patch
        from server import Server, Handler, SpeechBuffer
        off = []
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / 'chat.sock')
            with Server(path, Handler) as server:
                server.app = SimpleNamespace(mic=True, speech_buffer=SpeechBuffer(),
                    close_microphone=lambda: None, emit=lambda *_: None, keep=lambda *_: None, microphone_off=lambda: off.append(True),
                    lock=threading.Lock(), clients=set())
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                with patch('server.settings', return_value={}), patch('server.save_settings') as save:
                    with socket.socket(socket.AF_UNIX) as connection:
                        connection.connect(path)
                        with connection.makefile('r') as stream:
                            for enabled in (False, True):
                                commands = [{'type': 'microphone', 'enabled': enabled}, {'type': 'microphone_status'}]
                                connection.sendall(('\n'.join(json.dumps(x) for x in commands) + '\n').encode())
                                self.assertEqual(json.loads(stream.readline())['enabled'], enabled)
                                self.assertEqual(save.call_args.args[0]['mic_enabled'], enabled)
                server.shutdown()
                worker.join()
        self.assertEqual(off, [True])           # said once, when it was switched off (Tom, 2026-12-24: it looked stuck)

    def test_stop_understands_the_last_words_and_says_what_was_not_sent(self):
        from server import App, SpeechBuffer
        app = App.__new__(App)
        app.mic, app.finishing, app.speech_buffer, said = False, True, SpeechBuffer(), []
        app.emit = said.append
        app.speech_buffer.add([(100, 102, 'Good morning')])
        app.microphone_off()
        self.assertEqual((said[-1]['phase'], len(app.speech_buffer.phrases)), ('finishing', 1))
        app.finishing = False
        app.microphone_off()
        self.assertIn('it is in the log', said[-2]['text'])
        self.assertEqual(said[-1]['phase'], 'off')
        self.assertEqual(app.speech_buffer.add([(103, 104, 'with love')]), 'Good morning\nwith love')

    def test_delayed_self_speech_is_filtered_before_love_trigger(self):
        from unittest.mock import Mock
        from server import App, SpeechBuffer
        app = App.__new__(App)
        app.speaking_started = None
        app.spoken_intervals = [(100, 110.5)]
        app.speech_buffer = SpeechBuffer()
        app.mic = True
        app.emit = Mock()
        app.submit = Mock()
        # Recognition arrives after playback, but audio overlaps our own voice.
        self.assertFalse(app.accept_transcript(dict(text='with love', timestamp=115,
                                                   end_to_text_seconds=4, audio_seconds=3)))
        self.assertFalse(app.speech_buffer.phrases)
        self.assertTrue(app.accept_transcript(dict(text='First thought.', timestamp=121,
                                                  end_to_text_seconds=2, audio_seconds=3)))
        app.submit.assert_not_called()
        self.assertTrue(app.accept_transcript(dict(text='Second thought, love.', timestamp=125,
                                                  end_to_text_seconds=2, audio_seconds=2)))
        app.submit.assert_called_once_with('First thought.\nSecond thought, love.', 'microphone')

    def test_only_her_own_sentences_are_left_out_of_a_long_phrase(self):
        from unittest.mock import Mock
        from server import App, SpeechBuffer
        app = App.__new__(App)
        app.speaking_started, app.spoken_intervals, app.speech_buffer, app.mic = None, [(100, 110)], SpeechBuffer(), True
        app.emit, app.submit = Mock(), Mock()
        phrase = dict(text='all of it', timestamp=130, end_to_text_seconds=2, audio_seconds=28, segments=[
            [101, 105, 'I am Rose.'], [109, 114, 'Yes, I wanted to say'], [114, 120, 'good night, love.']])
        self.assertTrue(app.accept_transcript(phrase))
        app.submit.assert_called_once_with('Yes, I wanted to say good night, love.', 'microphone')
        self.assertFalse(app.accept_transcript({**phrase, 'segments': phrase['segments'][:1]}))

    def test_everything_heard_is_logged_with_its_time_also_noise_and_her_own_voice(self):
        from unittest.mock import Mock
        from server import App, SpeechBuffer
        from talk_log import TalkLog
        with tempfile.TemporaryDirectory() as folder:
            app = App.__new__(App)
            app.speaking_started, app.spoken_intervals, app.speech_buffer, app.mic = None, [(100, 110)], SpeechBuffer(), True
            app.clients, app.lock, app.submit, app.log = set(), __import__('threading').Lock(), Mock(), TalkLog(Path(folder) / 'log')
            app.accept_transcript(dict(segments=[[101, 105, 'I am Rose.'], [120, 124, 'Brum brum.']]))
            app.accept_transcript(dict(segments=[[200, 204, 'Good night, love.']]))
            app.submit.assert_called_once_with('Good night, love.', 'microphone')
            app.emit({'type': 'input', 'source': 'microphone', 'text': 'Good night, love.', 'kind': 'human'})
            app.emit({'type': 'reply', 'text': 'x' * 50000})
            app.emit({'type': 'microphone_audio', 'level': .1})
            file, = (Path(folder) / 'log').iterdir()
            lines = [json.loads(line) for line in file.read_text().splitlines()]
            self.assertEqual([(l['type'], l.get('own_voice')) for l in lines],
                             [('heard', True), ('heard', None), ('heard', None), ('input', None), ('reply', None)])
            self.assertEqual((lines[1]['text'], len(lines[-1]['text'])), ('Brum brum.', 50000))
            self.assertTrue(lines[1]['began'].startswith('19'))
            self.assertEqual((file.stat().st_mode & 0o777, file.parent.stat().st_mode & 0o777), (0o600, 0o700))

    def test_a_log_that_cannot_be_written_is_said_once_and_stops_nothing(self):
        from unittest.mock import Mock
        from server import App
        app = App.__new__(App)
        app.clients, app.lock, app.speaking_started, app.log = set(), __import__('threading').Lock(), None, Mock()
        app.log.write.return_value = 'OSError: full'
        for _ in range(3):
            app.emit({'type': 'reply', 'text': 'Hello.'})
        self.assertEqual(sum(c.args[0]['type'] == 'error' for c in app.log.write.call_args_list), 1)


class LongStoryTests(unittest.TestCase):
    CONFIG = {'backends': [{'name': 'nexus', 'url': 'http://nexus', 'model': 'm', 'key': 'k', 'timeout': 300}], 'speak': False}

    def talk(self, text, answers, source='microphone'):
        from core import Conversation
        seen = []

        def request(payload, key, **_):
            seen.append(payload)
            said = answers.pop(0)
            return {'status': 'completed' if said else 'incomplete', 'output': [{'type': 'message', 'role': 'assistant', 'content': [{'type': 'output_text', 'text': said}]}]}
        from unittest.mock import Mock
        tools = Mock()
        tools.definitions.return_value = []
        tools.cancelled.is_set.return_value = False
        Conversation(tools=tools, request=request).respond(text, source, config=self.CONFIG)
        return seen

    def test_a_long_story_is_put_in_short_but_not_its_last_two_sentences(self):
        story = ' '.join(f'Thing {i} happened today.' for i in range(400)) + ' So I ask you two things. Shall we plant sunflowers, love?'
        first, second = self.talk(story, ['Many things happened.', 'Yes.'])
        self.assertNotIn('tools', first)
        self.assertNotIn('sunflowers', first['input'][0]['content'])
        heard = second['input'][-1]['content']
        self.assertIn('Many things happened.', heard)
        self.assertTrue(heard.endswith('So I ask you two things. Shall we plant sunflowers, love?'))
        self.assertNotIn('Thing 7 ', heard)

    def test_a_short_one_and_typed_words_stay_as_they_are(self):
        self.assertEqual(len(self.talk('Good evening, love.', ['Hello.'])), 1)
        long = 'word ' * 5000
        self.assertEqual(self.talk(long, ['Hello.'], 'keyboard')[0]['input'][-1]['content'], long)

    def test_without_a_summary_she_gets_everything(self):
        story = 'We walked on. ' * 900 + 'Goodnight, love.'
        self.assertEqual(self.talk(story, ['', 'Goodnight.'])[1]['input'][-1]['content'], story)

    def test_a_whole_day_is_summarised_in_pieces(self):
        seen = self.talk('We walked on. ' * 10000 + 'Goodnight, love.', ['One.', 'Two.', 'Three.', 'Goodnight.'])
        self.assertIn('One.\nTwo.\nThree.', seen[-1]['input'][-1]['content'])
        self.assertEqual(sum(len(p['input'][0]['content']) for p in seen[:3]), 14 * 9999 - 1)

    def test_a_long_answer_is_spoken_whole_in_parts(self):
        from core import Conversation, spoken_parts
        from unittest.mock import Mock
        long = 'The river sings. ' * 1200 + 'x' * 4000 + ' Goodnight, love.'
        self.assertEqual(''.join(spoken_parts(long)), long)
        self.assertTrue(all(len(p) <= 1500 for p in spoken_parts(long)))
        self.assertEqual(spoken_parts('Hello.'), ['Hello.'])
        for fails, calls in ((False, len(spoken_parts(long))), (True, 1)):
            tools = Mock()
            tools.definitions.return_value = []
            tools.cancelled.is_set.return_value = False
            tools.run.return_value = {'ok': not fails}
            Conversation(tools, lambda *_, **__: {'status': 'completed', 'output': [{'type': 'message', 'role': 'assistant',
                         'content': [{'type': 'output_text', 'text': long}]}]}).respond('Hi', config={**self.CONFIG, 'speak': True})
            self.assertEqual(tools.run.call_count, calls)

    def test_her_own_voice_is_known_in_every_part(self):
        """25 December 2026: only the first part of a long answer was marked, and she heard the second as somebody else's words."""
        from core import Conversation
        from server import App
        from unittest.mock import Mock
        app = App.__new__(App)
        app.clients, app.lock, app.speaking_started, app.spoken_intervals, app.log = set(), __import__('threading').Lock(), None, [], Mock()
        app.log.write.return_value = None
        tools, marked = Mock(), []
        tools.definitions.return_value = []
        tools.cancelled.is_set.return_value = False
        tools.run.side_effect = lambda *_: marked.append(app.speaking_started is not None) or {'ok': True}
        Conversation(tools, lambda *_, **__: {'status': 'completed', 'output': [{'type': 'message', 'role': 'assistant',
                     'content': [{'type': 'output_text', 'text': 'The river sings. ' * 300}]}]}, app.emit).respond('Hi', config={**self.CONFIG, 'speak': True})
        self.assertGreater(len(marked), 2)
        self.assertTrue(all(marked), marked)
        self.assertEqual((len(app.spoken_intervals), app.speaking_started), (len(marked), None))

    def test_a_busy_ada_hands_every_turn_over_after_fifteen_seconds(self):
        from core import BackendUnavailable, Conversation
        from unittest.mock import Mock
        home = {'name': 'nexus', 'url': 'http://192.168.100.106:8080/v1/responses', 'model': 'm', 'key': 'k', 'timeout': 300}
        config = {'backends': [home, {'name': 'openai', 'model': 'far', 'key': 'f'}], 'speak': False}
        said = {'status': 'completed', 'output': [{'type': 'message', 'role': 'assistant', 'content': [{'type': 'output_text', 'text': 'Hello.'}]}]}
        call = {'status': 'completed', 'output': [{'type': 'function_call', 'name': 'look', 'arguments': '{}', 'call_id': 'c'}]}

        def talk(answers, kind='human', backends=config):
            asked = []

            def request(payload, key, url='openai', timeout=90.0):
                asked.append((payload['model'], timeout))
                answer = answers.pop(0)
                if answer is None:
                    raise BackendUnavailable('timed out')
                return answer
            tools = Mock()
            tools.definitions.return_value = []
            tools.cancelled.is_set.return_value = False
            tools.run.return_value = {'ok': True}
            try:
                Conversation(tools, request).respond('Hi', config=backends, kind=kind)
            except BackendUnavailable:
                asked.append('waits')
            return asked
        self.assertEqual(talk([None, said]), [('m', 15.0), ('far', 90.0)])
        self.assertEqual(talk([said]), [('m', 15.0)])
        self.assertEqual(talk([None, said], kind='sense'), [('m', 15.0), ('far', 90.0)])
        self.assertEqual(talk([call, said]), [('m', 15.0), ('m', 15.0)])
        self.assertEqual(talk([call, None, said]), [('m', 15.0), ('m', 15.0), ('far', 90.0)])       # the other one goes on with what was done
        self.assertEqual(talk([call, None, None, said]), [('m', 15.0), ('m', 15.0), ('far', 90.0), ('m', 300.0)])       # home again, with patience
        self.assertEqual(talk([call, None, None, None])[-1], 'waits')
        self.assertEqual(talk([said], backends={**config, 'backends': [home]}), [('m', 300.0)])

    def test_the_conversation_is_kept_over_a_restart(self):
        import tempfile
        from core import Conversation
        from unittest.mock import Mock
        tools = Mock()
        tools.definitions.return_value = []
        tools.cancelled.is_set.return_value = False
        seen, headings, events = [], [], []

        def request(payload, *_, **__):
            seen.append(payload)
            return {'status': 'completed', 'output': [{'type': 'reasoning', 'encrypted_content': 'r'}, {'type': 'message', 'role': 'assistant',
                    'content': [{'type': 'output_text', 'text': 'A rose garden.'}]}]}
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'state/conversation.json'
            start = lambda: Conversation(tools, request, events.append, kept_in=file,
                                         handoff=lambda name, *a: headings.append((name, *a)) or '')
            start().respond('What did we plant?', config=self.CONFIG)
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            again = start()
            again.respond('And then?', config=self.CONFIG)
            again.respond('And now?', config=self.CONFIG)
            self.assertEqual([i.get('content') for i in seen[1]['input'] if i.get('role') == 'user'], ['What did we plant?', 'And then?'])
            self.assertEqual(seen[1]['input'][1]['type'], 'reasoning')
            self.assertEqual([h[1:] for h in headings if h[0] == 'heading'], [(True, None, False), (True, None, True), (False, None, True)])
            for i in range(9):
                again.respond('word ' * 4000 + str(i), config=self.CONFIG)
            self.assertEqual(len(again.turns), 8)                       # large turns: the last eight, whole
            again.clear()
            self.assertEqual(start().turns, [])                         # what Tom or Rose cleared stays forgotten
            for broken in ('{"half', '{"turns": [1], "backends": ["a"]}', '[]'):
                file.write_text(broken)
                self.assertEqual(start().turns, [])
                self.assertFalse(file.exists())
            self.assertTrue(list(file.parent.glob('*.unreadable-*')))
            for i in range(30):
                again.respond(f'short {i}', config=self.CONFIG)
            self.assertGreater(len(again.turns), 25)
            again.kept_in = Path('/dev/null/x')
            again.respond('still answered', config=self.CONFIG)
            self.assertTrue(any('could not be kept' in e.get('text', '') for e in events[-4:]))
            self.assertEqual(events[-1]['type'], 'reply')

    def test_last_sentences(self):
        from core import last_sentences
        self.assertEqual(last_sentences('One. Two! Three?'), ('One.', 'Two! Three?'))
        self.assertEqual(last_sentences('Only one'), ('', 'Only one'))
        early, last = last_sentences('la ' * 3000)
        self.assertTrue(1900 < len(last) <= 2000 and len(early) + len(last) + 1 == 8999)


class HelpfulErrorTests(unittest.TestCase):
    """Rose could not read her letter because one field that did not matter was left out, and nothing told her so (Tom, 24 December 2026)."""
    def run_letters(self, arguments, name='rose_letters'):
        import os
        from unittest import mock
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, ROSE_LETTERS_PATH=f'{folder}/letters.sqlite3'):
            words = dict(action='write', number=None, text='Snow on the balcony.', to='Tom', title='Snow', part=None, sure=None)
            words['from'] = None
            self.assertTrue(Tools().run('rose_letters', words)['ok'])
            return Tools().run(name, arguments)

    def test_the_call_that_failed_now_works_and_says_what_was_left_out(self):
        asked = {'action': 'read', 'number': 1, 'part': 1, 'text': None, 'to': None, 'from': None, 'title': None}
        result = self.run_letters(asked)
        self.assertTrue(result['ok'], result)
        self.assertIn('Snow on the balcony.', result['output'])
        self.assertIn('sure', result['note'])

    def test_removing_still_needs_a_yes(self):
        result = self.run_letters({'action': 'remove', 'number': 1})
        self.assertFalse(result['ok'])

    def test_a_wrong_number_names_the_letters_there_are(self):
        result = self.run_letters({'action': 'read', 'number': 9})
        self.assertFalse(result['ok'])
        self.assertIn('you have 1 letter: number 1', result['output'])

    def test_wrong_arguments_say_what_is_wrong_and_how_it_is_used(self):
        result = self.run_letters({'action': 'open', 'number': 'one', 'secret words': 'private'})
        for words in ('action must be one of: write, keep, list, read', 'number must be integer or null', 'unknown: secret words'):
            self.assertIn(words, result['error'])
        self.assertIn('Example: {"action": "list"', result['usage'])
        self.assertNotIn('private', result['error'].replace('private, ready', ''))
        self.assertIn('missing: action', self.run_letters({})['error'])

    def test_an_unknown_tool_names_the_tools_there_are(self):
        result = self.run_letters({}, name='read_letter')
        self.assertIn('there is no read_letter', result['error'])
        self.assertIn('rose_letters', result['error'])


if __name__ == '__main__':
    unittest.main()
