"""The common agent (agent.py) with Lynx's real settings: her agent's tests, ported (H4).

Settings come from lynx/autonomy/noob-agent.json, the section packet LNX-H4 merges
into her noob.json, so these tests also prove that configuration."""

import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(HERE))
if __package__:
    from . import agent as la  # noqa: E402
    from .agent import Catalog, respond, Settings  # noqa: E402
else:
    import agent as la  # noqa: E402
    from agent import Catalog, respond, Settings  # noqa: E402

LYNX_SECTION = json.loads((NOOBIA / "lynx/autonomy/noob-agent.json").read_text())


def lynx_settings(**over):
    from autonomy.noob import Noob
    cfg = {"version": 2, "name": "lynx", "model": "qwen3.8:27b",   # her services, as in her live noob.json
           "services": {"brain": ["Nexus:8080/v1", "local:11434/v1"], "cloud_brain": ["https://api.openai.com/v1"]},
           "keys": {"brain": "/etc/lynx/nexus-inference.key"}}
    for k, v in LYNX_SECTION.items():
        if not k.startswith("_"):
            cfg[k] = {**cfg[k], **v} if isinstance(v, dict) and isinstance(cfg.get(k), dict) else v
    s = Settings.from_noob(Noob.from_v2(cfg))
    s.memory_db = None
    s.effective = None
    s.agents_md = Path("/nonexistent/AGENTS.md")
    s.dropin_dir = None
    s.power_mode = Path("/nonexistent/power-mode")
    for k, v in over.items():
        setattr(s, k, v)
    return s


class AgentTest(unittest.TestCase):
    """Her agent's cases on the direct (root) tool path."""

    def setUp(self):
        patcher = mock.patch.object(la.os, "geteuid", lambda: 0)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        la.use(lynx_settings(conversation_file=Path(self.tmp.name) / "conversation.json"))

    def test_a_wrong_tool_name_gets_a_hint(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('speak', 'lynx_media_play', 'forge_say', 'lynx_codex'):
                (root / f'{name}.json').write_text(json.dumps({'description': name, 'inputSchema': {'type': 'object'}}))
                (root / f'{name}.sh').write_text('echo ran')
            catalog = Catalog(root)
            self.assertIn('Did you mean lynx_media_play?', catalog.run('lyx_media_play', {})['error'])
            self.assertIn('Did you mean speak or forge_say?', catalog.run('say', {})['error'])
            self.assertNotIn('Did you mean', catalog.run('teleport', {})['error'])
            self.assertNotIn('lynx_codex', catalog.run('lynx_codx', {}, exclude={'lynx_codex'})['error'])
            self.assertTrue(catalog.run('speak', {})['ok'])
            with mock.patch.object(la.os, 'geteuid', lambda: 1000), \
                    mock.patch.object(la, 'broker_call', return_value={'ok': False, 'error': 'unknown tool'}):
                self.assertIn('Did you mean speak', catalog.run('say', {})['error'])
            with mock.patch.object(la.os, 'geteuid', lambda: 1000), \
                    mock.patch.object(la, 'broker_call', return_value={
                        'ok': False, 'error': 'tool broker unavailable: FileNotFoundError'}):
                self.assertIn('Did you mean speak', catalog.run('say', {})['error'])          # Iris: no broker at all
                self.assertIn('broker unavailable', catalog.run('forge_say', {})['error'])    # a real tool: the real reason
                self.assertEqual(catalog.run('lynx_codex', {}, exclude={'lynx_codex'})['error'],
                                 'Tool not available for this kind of job')

    def test_catalog_and_function_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'lynx_status.json').write_text(json.dumps({
                'description': 'Read Lynx status', 'protocol': 'json-stdin',
                'parameters': {'type': 'object', 'properties': {}, 'required': [],
                               'additionalProperties': False}, 'timeout': 2}))
            (root / 'lynx_status.sh').write_text('#!/bin/sh\nprintf "status=ready\\n"\n')
            catalog = Catalog(root)
            seen = []

            def send(base, key, payload):
                self.assertEqual(base, 'http://local')
                self.assertEqual(key, 'secret')
                self.assertFalse(payload['store'])
                self.assertEqual([x['name'] for x in payload['tools']], ['lynx_status'])
                seen.append(payload)
                if len(seen) == 1:
                    return {'status': 'completed', 'output': [{
                        'type': 'function_call', 'name': 'lynx_status',
                        'arguments': '{}', 'call_id': 'call_1'}]}
                self.assertEqual(payload['input'][-1]['type'], 'function_call_output')
                self.assertIn('status=ready', payload['input'][-1]['output'])
                return {'status': 'completed', 'output': [{
                    'type': 'message', 'content': [{'type': 'output_text',
                                                   'text': 'Lynx is ready.'}]}]}

            self.assertEqual(respond('How is Lynx?', catalog=catalog,
                                     choose=lambda: ('http://local', 'model', 'secret'),
                                     send=send), 'Lynx is ready.')

    def _catalog(self, root):
        (root / 'lynx_status.json').write_text(json.dumps({
            'description': 'Read Lynx status', 'protocol': 'json-stdin',
            'parameters': {'type': 'object', 'properties': {}, 'required': [],
                           'additionalProperties': False}, 'timeout': 2}))
        (root / 'lynx_status.sh').write_text('#!/bin/sh\nprintf "status=ready\\n"\n')
        (root / 'speak.json').write_text(json.dumps({
            'description': 'Speak', 'parameters': {'type': 'object', 'properties': {
                'text': {'type': 'string'}}, 'required': ['text'], 'additionalProperties': False}}))
        (root / 'speak.sh').write_text('#!/bin/sh\nprintf "said\\n"\n')
        return Catalog(root)

    def _run(self, prompt):
        payloads = []

        def send(base, key, payload):
            payloads.append(payload)
            if len(payloads) == 1:
                return {'status': 'completed', 'output': [{
                    'type': 'function_call', 'name': 'lynx_status',
                    'arguments': '{}', 'call_id': 'c1'}]}
            return {'status': 'completed', 'output': [{
                'type': 'message', 'content': [{'type': 'output_text', 'text': 'Purr.'}]}]}
        with tempfile.TemporaryDirectory() as directory:
            respond(prompt, catalog=self._catalog(Path(directory)),
                    choose=lambda: ('http://local', 'model', 'secret'), send=send)
        return payloads

    def _chat_that_always_wants_tools(self, rounds):
        """A chat where the model keeps calling tools; return the payloads it was sent and its answer."""
        payloads = []

        def send(base, key, payload):
            payloads.append(payload)
            if payload.get('tool_choice') == 'none':
                return {'status': 'completed', 'output': [{
                    'type': 'message', 'content': [{'type': 'output_text', 'text': 'Lynx is ready.'}]}]}
            return {'status': 'completed', 'output': [{
                'type': 'function_call', 'name': 'lynx_status', 'arguments': '{}',
                'call_id': f'c{len(payloads)}'}]}
        la.use(lynx_settings(conversation_file=Path(self.tmp.name) / "conversation.json",
                             max_tool_rounds=rounds))
        with tempfile.TemporaryDirectory() as directory:
            answer = respond('How is Lynx?', catalog=self._catalog(Path(directory)),
                             choose=lambda: ('http://local', 'model', 'secret'), send=send)
        return payloads, answer

    def test_last_tool_round_answers_in_words_instead_of_failing(self):
        # Iris, 2026-12-13: chats that still wanted a tool on the last round failed whole.
        payloads, answer = self._chat_that_always_wants_tools(3)
        self.assertEqual(answer, 'Lynx is ready.')
        self.assertEqual(len(payloads), 3)
        self.assertEqual([p.get('tool_choice') for p in payloads], [None, None, 'none'])
        notes = [i.get('content') for i in payloads[-1]['input'] if isinstance(i.get('content'), str)]
        self.assertTrue(any('last tool round' in n for n in notes))

    def test_max_tool_rounds_is_a_setting_and_defaults_to_three(self):
        self.assertEqual(Settings().max_tool_rounds, 3)
        payloads, answer = self._chat_that_always_wants_tools(6)
        self.assertEqual(len(payloads), 6)
        self.assertEqual(payloads[-1].get('tool_choice'), 'none')
        from autonomy.noob import Noob
        cfg = {"version": 2, "name": "iris", "agent": {"max_tool_rounds": 99}}
        self.assertEqual(Settings.from_noob(Noob.from_v2(cfg)).max_tool_rounds, 8)   # clamped

    def _chat_reply(self, reply='**Hi** Tom!\n- I am here', **over):
        payloads, spoken = [], []

        def send(base, key, payload):
            payloads.append(payload)
            return {'status': 'completed', 'output': [{
                'type': 'message', 'content': [{'type': 'output_text', 'text': reply}]}]}
        la.use(lynx_settings(conversation_file=Path(self.tmp.name) / "conversation.json", **over))
        with tempfile.TemporaryDirectory() as directory:
            catalog = self._catalog(Path(directory))
            real = catalog.run
            catalog.run = lambda name, args, *a, **k: (spoken.append((name, args)), real(name, args, *a, **k))[1]
            answer = respond('CHAT: Tom: hello', catalog=catalog,
                             choose=lambda: ('http://local', 'model', 'secret'), send=send)
        return payloads, spoken, answer

    def test_speak_replies_speaks_the_written_chat_reply_once(self):
        payloads, spoken, answer = self._chat_reply(speak_replies=True, speak_tool='speak')
        self.assertEqual(answer, '**Hi** Tom!\n- I am here')          # the page still gets the text
        self.assertEqual(spoken, [('speak', {'text': 'Hi Tom! I am here'})])
        self.assertIn('spoken aloud', payloads[0]['instructions'])

    def test_speak_replies_drops_leaked_reasoning_before_speech(self):
        for reply in ('<think>draft answer</think> Iris is here.',
                      'draft answer </think> Iris is here.'):
            with self.subTest(reply=reply):
                _, spoken, answer = self._chat_reply(reply=reply, speak_replies=True, speak_tool='speak')
                self.assertEqual(answer, 'Iris is here.')
                self.assertEqual(spoken, [('speak', {'text': 'Iris is here.'})])

    def test_speak_replies_hides_her_talk_tool_from_the_model(self):
        # Tom 2026-12-13: Iris has no talk tool; she speaks only through replies and forge_say.
        payloads, _, _ = self._chat_reply(speak_replies=True, speak_tool='speak')
        names = {t.get('name') for t in payloads[0]['tools']}
        self.assertNotIn('speak', names)
        self.assertIn('no speaking tool', payloads[0]['instructions'])
        self.assertIn('forge_say', payloads[0]['instructions'])

    def test_speak_replies_speaks_a_sense_reply_once_without_a_voice_rule(self):
        payloads, spoken = [], []

        def send(base, key, payload):
            payloads.append(payload)
            if len(payloads) == 1:
                return {'status': 'completed', 'output': [{'type': 'function_call', 'name': 'speak',
                                                           'arguments': '{"text": "sneaky"}', 'call_id': 'c1'}]}
            return {'status': 'completed', 'output': [{
                'type': 'message', 'content': [{'type': 'output_text', 'text': 'It got dark.'}]}]}
        la.use(lynx_settings(conversation_file=Path(self.tmp.name) / "conversation.json",
                             speak_replies=True, speak_tool='speak', one_round=False))
        with tempfile.TemporaryDirectory() as directory:
            catalog = self._catalog(Path(directory))
            real = catalog.run
            catalog.run = lambda name, args, *a, **k: (spoken.append((name, args)), real(name, args, *a, **k))[1]
            respond('SENSE: The light went dim.', catalog=catalog,
                    choose=lambda: ('http://local', 'model', 'secret'), send=send)
        self.assertNotIn('Voice rule', payloads[0]['instructions'])
        self.assertNotIn('speak', {t.get('name') for t in payloads[0]['tools']})
        self.assertEqual(spoken[0][0], 'speak')                       # her model's call is refused...
        self.assertEqual([a for n, a in spoken[1:] if n == 'speak'], [{'text': 'It got dark.'}])  # ...her words are spoken once

    def test_reply_after_a_spoken_forge_say_is_not_spoken_again(self):
        # Tom 2026-12-13 "Iris now speaks twice": she answered Lynx with forge_say and wrote
        # the same words as her reply; both were spoken.
        msg = 'Lynx, that is a beautiful question, and I want to answer it honestly.'
        payloads, spoken = [], []

        def send(base, key, payload):
            payloads.append(payload)
            if len(payloads) == 1:
                return {'status': 'completed', 'output': [
                    {'type': 'function_call', 'name': 'lynx_status', 'arguments': '{}', 'call_id': 'c0'},
                    {'type': 'function_call', 'name': 'forge_say',
                     'arguments': json.dumps({'to': 'Lynx', 'message': msg}), 'call_id': 'c1'}]}
            return {'status': 'completed', 'output': [{
                'type': 'message', 'content': [{'type': 'output_text', 'text': 'I told Lynx: ' + msg.lower()}]}]}
        la.use(lynx_settings(conversation_file=Path(self.tmp.name) / "conversation.json",
                             speak_replies=True, speak_tool='speak', one_round=False,
                             data_tools=frozenset({'lynx_status'})))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = self._catalog(root)
            (root / 'forge_say.json').write_text(json.dumps({
                'description': 'Say', 'parameters': {'type': 'object', 'properties': {
                    'to': {'type': 'string'}, 'message': {'type': 'string'}}, 'required': ['message'],
                    'additionalProperties': False}}))
            (root / 'forge_say.sh').write_text('#!/bin/sh\nprintf "sent\\n"\n')
            catalog = Catalog(root)
            real = catalog.run
            catalog.run = lambda name, args, *a, **k: (spoken.append((name, args)), real(name, args, *a, **k))[1]
            respond('CHAT: Lynx: what do you do with the sounds?', catalog=catalog,
                    choose=lambda: ('http://local', 'model', 'secret'), send=send)
        said = [a['text'] for n, a in spoken if n == 'speak']
        self.assertEqual(len(payloads), 2)               # a sensor read takes her to a second round
        self.assertEqual(len(said), 1, said)

    def test_replies_are_not_spoken_unless_asked(self):
        payloads, spoken, _ = self._chat_reply()
        self.assertEqual(spoken, [])
        self.assertNotIn('spoken aloud', payloads[0]['instructions'])

    def test_spoken_text_drops_markdown(self):
        self.assertEqual(la.spoken_text('# Title\n**Bold** and `code` [tools: x]\n1. first\n2. second.'),
                         'Title. Bold and code. first. second.')

    def test_last_private_backend_is_tried_even_if_its_health_check_fails(self):
        nexus = {'name': 'n', 'tier': 'nexus', 'base_url': 'http://nexus/v1', 'model': 'm', 'key_path': '/k'}
        local = {'name': 'l', 'tier': 'local', 'base_url': 'http://local/v1', 'model': 'm2', 'key_path': '/k'}
        la.use(lynx_settings(backends=[nexus]))
        self.assertEqual(la.backend(check=lambda u: False, key_reader=lambda p: 'k')[0], 'http://nexus')
        la.use(lynx_settings(backends=[nexus, local]))   # with another tier left, a sick one is skipped
        self.assertEqual(la.backend(check=lambda u: 'local' in u, key_reader=lambda p: 'k')[0], 'http://local')

    def test_sense_job_is_one_call_with_a_tool_and_no_thinking(self):
        for prompt in ('SENSE: You see a cat.', '[sense] legacy job ... cat'):
            payloads = self._run(prompt)
            self.assertEqual(len(payloads), 1, "Tom 2026-11-24: one Qwen call per sense")
            self.assertEqual(payloads[0].get('tool_choice'), 'required')
            self.assertEqual(payloads[0].get('reasoning'), {'effort': 'none'})

    def test_sense_offers_only_expressive_tools_with_media_names(self):
        payloads = []
        def send(base, key, payload):
            payloads.append(payload)
            return {'status': 'completed', 'output': [{'type': 'function_call', 'name': 'speak',
                                                       'arguments': '{"text": "Hi."}', 'call_id': 'c1'}]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = self._catalog(root)
            for name, out in (('speak', 'said'), ('lynx_media_play', 'played'),
                              ('lynx_media_catalog', '{"sounds": ["chime"], "images": ["02_talking"]}')):
                (root / f'{name}.json').write_text(json.dumps({'description': name, 'parameters': {
                    'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': [],
                    'additionalProperties': False}}))
                (root / f'{name}.sh').write_text("#!/bin/sh\nprintf '%s'\n" % out)
            self.assertEqual(respond('SENSE: You see a cat.', catalog=catalog,
                                     choose=lambda: ('http://local', 'model', 'secret'), send=send), 'Hi.')
        tools = {t['name']: t for t in payloads[0]['tools']}
        self.assertEqual(set(tools), {'speak', 'lynx_media_play'}, "status/catalog not offered")
        self.assertIn('chime', tools['lynx_media_play']['description'])
        self.assertIn('02_talking', tools['lynx_media_play']['description'])

    def test_one_call_answer_is_what_she_said(self):
        one_round_answer = la.one_round_answer
        calls = [{'name': 'vibrate', 'arguments': '{}'},
                 {'name': 'speak', 'arguments': '{"text": "I hear you."}'}]
        self.assertEqual(one_round_answer([], calls), 'I hear you.')
        self.assertEqual(one_round_answer([], calls[:1]), '(vibrate)')

    def test_chat_may_read_a_tool_answer_first(self):
        payloads = self._run('CHAT: what is your status?')
        self.assertEqual(len(payloads), 2)
        self.assertNotIn('tool_choice', payloads[0])

    def test_sense_job_never_gets_codex(self):
        payloads = []

        def send(base, key, payload):
            payloads.append(payload)
            if len(payloads) == 1:  # a model that calls codex anyway is refused
                return {'status': 'completed', 'output': [{
                    'type': 'function_call', 'name': 'lynx_codex',
                    'arguments': '{"prompt": "x"}', 'call_id': 'c1'}]}
            return {'status': 'completed', 'output': [{
                'type': 'message', 'content': [{'type': 'output_text', 'text': 'Purr.'}]}]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = self._catalog(root)
            (root / 'lynx_codex.json').write_text(json.dumps({
                'description': 'code', 'parameters': {'type': 'object', 'properties': {
                    'prompt': {'type': 'string'}}, 'required': ['prompt'],
                    'additionalProperties': False}}))
            (root / 'lynx_codex.sh').write_text('#!/bin/sh\necho RAN > ' + str(root / 'ran') + '\n')
            respond('[sense] something seen', catalog=catalog,
                    choose=lambda: ('http://local', 'model', 'secret'), send=send)
            self.assertNotIn('lynx_codex', [t['name'] for t in payloads[0]['tools']])
            self.assertNotIn('lynx_status', [t['name'] for t in payloads[0]['tools']])  # lookups too
            self.assertIn('speak', [t['name'] for t in payloads[0]['tools']])
            self.assertEqual(len(payloads), 1)                # one call: no second round
            self.assertFalse((root / 'ran').exists())          # codex refused, never ran
            # An ordinary question still has codex.
            payloads.clear()
            respond('Please write me a script', catalog=catalog,
                    choose=lambda: ('http://local', 'model', 'secret'), send=send)
            self.assertIn('lynx_codex', [t['name'] for t in payloads[0]['tools']])

    def test_ordinary_question_is_not_forced(self):
        payloads = self._run('How is Lynx?')
        self.assertNotIn('tool_choice', payloads[0])

    def test_instructions_come_from_her_files(self):
        with tempfile.TemporaryDirectory() as directory:
            md = Path(directory) / "AGENTS.md"
            md.write_text("# Lynx\nYou are Lynx.")
            eff = Path(directory) / "EFFECTIVE_AGENT.md"
            la.use(lynx_settings(agents_md=md, effective=eff))
            self.assertEqual(la.effective_instructions(), "# Lynx\nYou are Lynx.")   # no life story yet
            eff.write_text("# Lynx\nYou are Lynx.\n\n## Life so far\nWoke up.")
            self.assertIn("Life so far", la.effective_instructions())

    def test_rejects_unlisted_tool_arguments(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'lynx_status.json').write_text(json.dumps({
                'description': 'Read Lynx status', 'protocol': 'json-stdin',
                'parameters': {'type': 'object', 'properties': {}, 'required': [],
                               'additionalProperties': False}}))
            (root / 'lynx_status.sh').write_text('#!/bin/sh\nexit 99\n')
            self.assertEqual(Catalog(root).run('lynx_status', {'extra': 1})['error'],
                             'Invalid tool arguments')

    def test_native_mcp_input_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'lynx_mcp_test.json').write_text(json.dumps({
                'name': 'lynx_mcp_test',
                'description': 'Native MCP tool test',
                'inputSchema': {'type': 'object', 'properties': {'target': {'type': 'string'}},
                               'required': ['target'], 'additionalProperties': False},
                'timeout': 5}))
            (root / 'lynx_mcp_test.sh').write_text('#!/bin/sh\ncat\n')
            catalog = Catalog(root)
            defs = catalog.definitions()
            self.assertEqual(len(defs), 1)
            self.assertEqual(defs[0]['name'], 'lynx_mcp_test')
            self.assertIn('target', defs[0]['parameters']['properties'])

    def test_sense_without_speech_enforces_speech(self):
        def send(base, key, payload):
            return {'status': 'completed', 'output': [
                {'type': 'function_call', 'name': 'scan_cellular', 'arguments': '{"fork": true}', 'call_id': 'c1'}
            ]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'scan_cellular.json').write_text(json.dumps({
                'description': 'Scan cellular', 'parameters': {'type': 'object', 'properties': {'fork': {'type': 'boolean'}}, 'required': [], 'additionalProperties': False}
            }))
            (root / 'scan_cellular.sh').write_text('#!/bin/sh\nprintf "ok\\n"\n')
            (root / 'speak.json').write_text(json.dumps({
                'description': 'Speak', 'parameters': {'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': ['text'], 'additionalProperties': False}
            }))
            (root / 'speak.sh').write_text('#!/bin/sh\nprintf "said\\n"\n')
            catalog = Catalog(root)
            ans = respond('SENSE: It is dark.', catalog=catalog,
                          choose=lambda: ('http://local', 'model', 'secret'), send=send)
            # No mechanical fallback narration ("Scouting my cellular airspace." / "Giving a gentle buzz.")
            self.assertEqual(ans, '(scan_cellular)')

    def test_sense_silent_tool_prompts_spoken_followup(self):
        payloads = []

        def send(base, key, payload):
            payloads.append(payload)
            if len(payloads) == 1:
                return {'status': 'completed', 'output': [
                    {'type': 'function_call', 'name': 'vibrate', 'arguments': '{}', 'call_id': 'c1'}
                ]}
            return {'status': 'completed', 'output': [
                {'type': 'function_call', 'name': 'speak',
                 'arguments': '{"text": "Just stretching my whiskers!"}', 'call_id': 'c2'}
            ]}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'vibrate.json').write_text(json.dumps({
                'description': 'Buzz', 'parameters': {'type': 'object', 'properties': {}, 'required': [], 'additionalProperties': False}
            }))
            (root / 'vibrate.sh').write_text('#!/bin/sh\nprintf "ok\\n"\n')
            (root / 'speak.json').write_text(json.dumps({
                'description': 'Speak', 'parameters': {'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': ['text'], 'additionalProperties': False}
            }))
            (root / 'speak.sh').write_text('#!/bin/sh\nprintf "said\\n"\n')
            catalog = Catalog(root)
            ans = respond('SENSE: A soft tap on the screen.', catalog=catalog,
                          choose=lambda: ('http://local', 'model', 'secret'), send=send)
            self.assertEqual(len(payloads), 2)
            self.assertEqual(ans, 'Just stretching my whiskers!')
            self.assertIn('Voice rule', payloads[0]['instructions'])

    def test_forge_say_is_verbalized_aloud(self):
        spoken = []

        def send(base, key, payload):
            return {'status': 'completed', 'output': [
                {'type': 'function_call', 'name': 'forge_say',
                 'arguments': '{"to": "Banshee", "message": "Hello across the Forge!"}', 'call_id': 'c1'}
            ]}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'forge_say.json').write_text(json.dumps({
                'description': 'Forge talk',
                'parameters': {'type': 'object', 'properties': {
                    'to': {'type': 'string'}, 'message': {'type': 'string'}},
                    'required': ['to', 'message'], 'additionalProperties': False}
            }))
            (root / 'forge_say.sh').write_text('#!/bin/sh\nprintf \'{"ok": true}\'\n')
            spoken_file = root / 'spoken.txt'
            (root / 'speak.json').write_text(json.dumps({
                'description': 'Speak',
                'parameters': {'type': 'object', 'properties': {'text': {'type': 'string'}},
                               'required': ['text'], 'additionalProperties': False}
            }))
            (root / 'speak.sh').write_text(f'#!/bin/sh\ncat > {spoken_file}\nprintf "said\\n"\n')
            catalog = Catalog(root)
            ans = respond('CHAT: Banshee: hi!', catalog=catalog,
                          choose=lambda: ('http://local', 'model', 'secret'), send=send)
            self.assertTrue(spoken_file.exists(), 'forge_say message should be spoken aloud')
            self.assertIn('To Banshee: Hello across the Forge!', spoken_file.read_text())
            self.assertIn('Hello across the Forge!', ans)

    def test_forge_say_not_double_spoken_when_speak_already_called(self):
        def send(base, key, payload):
            return {'status': 'completed', 'output': [
                {'type': 'function_call', 'name': 'forge_say',
                 'arguments': '{"to": "Banshee", "message": "Ready for the test!"}', 'call_id': 'c1'},
                {'type': 'function_call', 'name': 'speak',
                 'arguments': '{"text": "I heard the call and I am ready."}', 'call_id': 'c2'},
            ]}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'forge_say.json').write_text(json.dumps({
                'description': 'Forge talk',
                'parameters': {'type': 'object', 'properties': {
                    'to': {'type': 'string'}, 'message': {'type': 'string'}},
                    'required': ['to', 'message'], 'additionalProperties': False}
            }))
            (root / 'forge_say.sh').write_text('#!/bin/sh\nprintf \'{"ok": true}\'\n')
            spoken_log = root / 'spoken.log'
            (root / 'speak.json').write_text(json.dumps({
                'description': 'Speak',
                'parameters': {'type': 'object', 'properties': {'text': {'type': 'string'}},
                               'required': ['text'], 'additionalProperties': False}
            }))
            (root / 'speak.sh').write_text(f'#!/bin/sh\ncat >> {spoken_log}\nprintf "\\n" >> {spoken_log}\nprintf "said\\n"\n')
            catalog = Catalog(root)
            respond('SENSE: You heard someone say: "talk to Banshee".', catalog=catalog,
                    choose=lambda: ('http://local', 'model', 'secret'), send=send)
            lines = [ln for ln in spoken_log.read_text().splitlines() if ln.strip()]
            self.assertEqual(len(lines), 1, f'expected exactly 1 speak call, got {lines!r}')

    def test_persistent_conversation_memory_with_context_shifting(self):
        with tempfile.TemporaryDirectory() as directory:
            mem_file = Path(directory) / 'conversation.json'
            la.settings().conversation_file = mem_file
            if True:
                # 1. Fill past ACTIVE_TURNS_MAX with LLM compaction mock
                compact_calls = []
                def fake_send(base, key, payload):
                    if 'memory compactor' in payload.get('instructions', ''):
                        compact_calls.append(payload['input'][0]['content'])
                        return {'status': 'completed', 'output': [
                            {'type': 'message', 'content': [{'type': 'output_text',
                                                             'text': 'Noob asked Lynx to inspect air traffic and check the LAN.'}]}
                        ]}
                    return {'status': 'completed', 'output': [
                        {'type': 'message', 'content': [{'type': 'output_text', 'text': 'Got it.'}]}
                    ]}

                for i in range(la.ACTIVE_TURNS_MAX + 1):
                    la.record_conversation_turn(
                        f'SENSE: turn {i}', f'reply {i}', tools=['speak'],
                        base='http://local', model='qwen', key='k', send=fake_send,
                        path=mem_file, now=1000.0 + i * 60,
                    )

                state = la.load_conversation(path=mem_file)
                self.assertEqual(state['compactions'], 1)
                self.assertEqual(len(compact_calls), 1)
                self.assertEqual(state['summary'], 'Noob asked Lynx to inspect air traffic and check the LAN.')
                self.assertEqual(len(state['turns']), la.ACTIVE_TURNS_MAX + 1 - la.SHIFT_BATCH)
                self.assertEqual(state['turns'][0]['prompt'], f'SENSE: turn {la.SHIFT_BATCH}')

                # 2. Subsequent respond() injects both persistent summary AND active turns
                seen_payloads = []
                def capture_send(base, key, payload):
                    seen_payloads.append({'instructions': payload['instructions'], 'input': list(payload['input'])})
                    return fake_send(base, key, payload)

                catalog = Catalog(Path(directory))
                respond('CHAT: What did we just talk about?', catalog=catalog,
                        choose=lambda: ('http://local', 'qwen', 'k'), send=capture_send)
                self.assertIn('PERSISTENT MEMORY', seen_payloads[0]['instructions'])
                self.assertIn('inspect air traffic', seen_payloads[0]['instructions'])
                self.assertIn(f'SENSE: turn {la.SHIFT_BATCH}', seen_payloads[0]['instructions'])
                # Input stays a clean single user message so Qwen always emits real tool calls
                self.assertEqual(len(seen_payloads[0]['input']), 1)
                self.assertRegex(seen_payloads[0]['input'][0]['content'], r'^\(It is \w+, \d+ \w+ \d{4}, \d\d:\d\d.*\.\)\nCHAT: What did we just talk about\?$')

                # 2b. Air capture SENSE prompt attaches full pcap report
                rep_file = Path(directory) / 'air_capture_report.txt'
                rep_file.write_text('[1] 192.168.100.106.44994 > 192.168.100.107.2222: tcp 42\n * Ch 6 SSID: NOOBIA\n')
                la.settings().context_files[0]['file'] = str(rep_file)
                if True:
                    seen_payloads.clear()
                    respond('SENSE: Air traffic capture on any captured 60 packets.', catalog=catalog,
                            choose=lambda: ('http://local', 'qwen', 'k'), send=capture_send)
                    self.assertIn('FULL PCAP & AIRSPACE DATA', seen_payloads[0]['input'][0]['content'])
                    self.assertIn('192.168.100.106.44994 > 192.168.100.107.2222', seen_payloads[0]['input'][0]['content'])

                # 3. Fallback deterministic compaction when LLM fails
                def failing_send(base, key, payload):
                    raise RuntimeError('ollama busy')
                fb = la._summarize_shift('Earlier summary.', [{'prompt': 'P1', 'reply': 'R1'}],
                                         'http://local', 'qwen', 'k', failing_send)
                self.assertIn('Earlier summary.', fb)
                self.assertIn('P1', fb)
                self.assertIn('R1', fb)

    def test_multiple_tool_calls_execute_in_parallel(self):
        import time as _time
        def send(base, key, payload):
            return {'status': 'completed', 'output': [
                {'type': 'function_call', 'name': 'speak', 'arguments': '{"text": "Starting now."}', 'call_id': 'c1'},
                {'type': 'function_call', 'name': 'vibrate', 'arguments': '{}', 'call_id': 'c2'},
            ]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'speak.json').write_text(json.dumps({
                'description': 'Speak', 'parameters': {'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': ['text'], 'additionalProperties': False}
            }))
            (root / 'speak.sh').write_text('#!/bin/sh\nsleep 0.25\nprintf "said\\n"\n')
            (root / 'vibrate.json').write_text(json.dumps({
                'description': 'Vibrate', 'parameters': {'type': 'object', 'properties': {}, 'additionalProperties': False}
            }))
            (root / 'vibrate.sh').write_text('#!/bin/sh\nsleep 0.25\nprintf "buzzed\\n"\n')
            catalog = Catalog(root)
            t0 = _time.monotonic()
            ans = respond('SENSE: Someone tapped your screen.', catalog=catalog,
                          choose=lambda: ('http://local', 'model', 'secret'), send=send)
            elapsed = _time.monotonic() - t0
            self.assertEqual(ans, 'Starting now.')
            # Two 0.25s tools in parallel should finish well under 0.45s (sequential would be >= 0.50s)
            self.assertLess(elapsed, 0.45)

    def test_dropin_tool_auto_discovered_in_sense_mode(self):
        from tool_registry import install_tool
        with tempfile.TemporaryDirectory() as base_dir, tempfile.TemporaryDirectory() as drop_dir:
            install_tool(
                'custom_ping',
                'Custom drop-in ping tool.',
                'import json\nprint(json.dumps({"ok": True, "pong": 42}))\n',
                target_dir=drop_dir,
            )
            catalog = Catalog(Path(base_dir), dropin_dir=Path(drop_dir))
            seen_tools = []
            def send(base, key, payload):
                seen_tools.extend(t['name'] for t in payload.get('tools', []))
                return {'status': 'completed', 'output': [
                    {'type': 'function_call', 'name': 'custom_ping', 'arguments': '{}', 'call_id': 'c1'}
                ]}
            ans = respond('SENSE: Testing dropin.', catalog=catalog,
                          choose=lambda: ('http://local', 'model', 'secret'), send=send)
            self.assertIn('custom_ping', seen_tools)
            self.assertEqual(ans, '(custom_ping)')


class OneDatabaseTest(unittest.TestCase):
    def test_conversation_lives_in_memory_db(self):
        from autonomy.memory.store import MemoryStore
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "memory.db"
            MemoryStore(db).set_conversation({"summary": "old", "turns": [], "compactions": 2})
            fallback = Path(directory) / "conversation.json"
            la.use(lynx_settings(memory_db=db, conversation_file=fallback))
            la.record_conversation_turn("CHAT: hi", "Hello Tom.")
            state = MemoryStore(db).conversation()
            self.assertEqual(state["summary"], "old")
            self.assertEqual(state["turns"][-1]["reply"], "Hello Tom.")
            self.assertFalse(fallback.exists())

    def test_canned_phrases_never_stored(self):
        with tempfile.TemporaryDirectory() as directory:
            f = Path(directory) / "c.json"
            la.use(lynx_settings(conversation_file=f))
            la.record_conversation_turn("SENSE: tap", "Giving a gentle buzz.")
            self.assertEqual(la.load_conversation()["turns"], [])


class BackendTest(unittest.TestCase):
    def test_private_first_then_cloud_only_when_allowed_and_key_reads(self):
        # Default: allow_cloud_fallback is False (G1 consent gate) — cloud stays dormant even with a key.
        la.use(lynx_settings())
        names = [(b["tier"], b["base_url"]) for b in la.settings().backends]
        self.assertEqual(names[0][0], "nexus")
        self.assertTrue(names[0][1].endswith(":8080/v1"))
        self.assertEqual(names[-1], ("cloud", "https://api.openai.com/v1"))
        base, model, key, tier = la.backend(check=lambda url: True, key_reader=lambda p: "k")
        self.assertEqual((tier, model), ("nexus", "qwen3.8:27b"))
        self.assertFalse(base.endswith("/v1"))
        # With allow_cloud_fallback=False, even if Nexus is down and key reads, cloud is NOT chosen
        # (last private tier 'local' is tried instead).
        dormant = la.backend(check=lambda url: False, key_reader=lambda p: "k")
        self.assertEqual(dormant[3], "local")

        # With allow_cloud_fallback=True, cloud is chosen when private tiers are down and key reads.
        la.use(lynx_settings(allow_cloud_fallback=True))
        down = la.backend(check=lambda url: False, key_reader=lambda p: "k")
        self.assertEqual(down[1:], ("gpt-5.4-mini", "k", "cloud"))
        def no_files(path):
            raise OSError(path)
        with self.assertRaises(RuntimeError):
            la.backend(check=lambda url: False, key_reader=no_files)

    def test_cloud_daily_token_limit_and_utc_reset(self):
        with tempfile.TemporaryDirectory() as directory:
            usage_file = Path(directory) / "cloud_usage.json"
            la.use(lynx_settings(allow_cloud_fallback=True, cloud_daily_token_limit=1000,
                                 cloud_usage_file=usage_file))
            day1 = 1766188800.0  # 2025-12-20 00:00:00 UTC
            day2 = day1 + 86400.0
            self.assertTrue(la.cloud_budget_ok(path=usage_file, limit=1000, now=day1))
            st = la.record_cloud_usage({"input_tokens": 600, "output_tokens": 400, "total_tokens": 1000},
                                       path=usage_file, now=day1)
            self.assertEqual(st["tokens"], 1000)
            self.assertEqual(st["calls"], 1)
            self.assertEqual(usage_file.stat().st_mode & 0o777, 0o600)
            self.assertFalse(la.cloud_budget_ok(path=usage_file, limit=1000, now=day1))
            # Next UTC day resets cleanly
            self.assertTrue(la.cloud_budget_ok(path=usage_file, limit=1000, now=day2))

    def test_cloud_spillover_env_prefers_cloud_only_when_allowed(self):
        with tempfile.TemporaryDirectory() as directory:
            usage_file = Path(directory) / "cloud_usage.json"
            os.environ["NOOBIA_CLOUD_SPILLOVER"] = "1"
            try:
                la.use(lynx_settings(allow_cloud_fallback=False, cloud_usage_file=usage_file))
                self.assertEqual(la.backend(check=lambda url: True, key_reader=lambda p: "k")[3], "nexus")
                la.use(lynx_settings(allow_cloud_fallback=True, cloud_usage_file=usage_file))
                self.assertEqual(la.backend(check=lambda url: True, key_reader=lambda p: "k")[3], "cloud")
            finally:
                os.environ.pop("NOOBIA_CLOUD_SPILLOVER", None)

    def test_cloud_turn_emits_loud_audit_and_records_usage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            usage_file = root / "cloud_usage.json"
            la.use(lynx_settings(allow_cloud_fallback=True, cloud_usage_file=usage_file,
                                 conversation_file=root / "conv.json", memory_db=None))
            events = []
            def fake_send(base, key, payload):
                return {
                    "status": "completed",
                    "output": [{"type": "message", "content": [{"type": "output_text", "text": "Hello from cloud."}]}],
                    "usage": {"input_tokens": 120, "output_tokens": 30, "total_tokens": 150},
                }
            ans = respond("CHAT: hi", catalog=Catalog(root / "empty"),
                          choose=lambda: ("https://api.openai.com", "gpt-5.4-mini", "k", "cloud"),
                          send=fake_send, record=events.append)
            self.assertEqual(ans, "Hello from cloud.")
            kinds = [e["event"] for e in events]
            self.assertIn("cloud_fallback_fired", kinds)
            self.assertIn("cloud_usage", kinds)
            self.assertEqual(la.read_cloud_usage(path=usage_file)["tokens"], 150)

    def test_tool_definitions_use_strict_false_for_openai_optional_params(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "demo.json").write_text(json.dumps({
                "description": "Demo tool",
                "parameters": {"type": "object", "properties": {"seconds": {"type": "integer"}}, "required": []},
            }))
            (root / "demo.sh").write_text("#!/bin/sh\necho ok\n")
            defs = Catalog(root).definitions()
            self.assertEqual(len(defs), 1)
            self.assertFalse(defs[0]["strict"])

    def test_openai_daily_limit_rolls_over_to_deepseek(self):
        with tempfile.TemporaryDirectory() as directory:
            usage_file = Path(directory) / "cloud_usage.json"
            backends = [
                {"name": "nexus-brain", "tier": "nexus", "base_url": "http://nexus:8080/v1", "model": "qwen3.8:27b", "key_path": "/k"},
                {"name": "openai", "tier": "cloud", "base_url": "https://api.openai.com/v1", "model": "gpt-5.4-mini",
                 "key_path": "/k-oa", "daily_token_limit": 1000},
                {"name": "deepseek", "tier": "cloud", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-flash",
                 "key_path": "/k-ds"},
            ]
            la.use(lynx_settings(allow_cloud_fallback=True, backends=backends, cloud_usage_file=usage_file))
            # Before OpenAI hits limit -> OpenAI wins
            first = la.backend(check=lambda u: False, key_reader=lambda p: "key-" + p)
            self.assertEqual((first[1], first[3]), ("gpt-5.4-mini", "cloud"))
            # After OpenAI hits its 1000-token daily limit -> DeepSeek wins automatically
            la.record_cloud_usage({"total_tokens": 1000}, path=usage_file, provider="openai")
            second = la.backend(check=lambda u: False, key_reader=lambda p: "key-" + p)
            self.assertEqual((second[1], second[3]), ("deepseek-flash", "cloud"))
            # Explicit provider override works too
            os.environ["NOOBIA_CLOUD_PROVIDER"] = "deepseek"
            try:
                third = la.backend(check=lambda u: True, key_reader=lambda p: "key-" + p)
                self.assertEqual((third[1], third[3]), ("deepseek-flash", "cloud"))
            finally:
                os.environ.pop("NOOBIA_CLOUD_PROVIDER", None)

    def test_hourly_and_request_limits_and_live_cloud_failover(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            usage_file = root / "cloud_usage.json"
            k_groq = root / "groq.key"
            k_oa = root / "oa.key"
            k_groq.write_text("gsk-test\n")
            k_oa.write_text("sk-test\n")
            backends = [
                {"name": "groq", "tier": "cloud", "base_url": "https://api.groq.com/openai/v1",
                 "model": "qwen/qwen3.8-27b", "key_path": str(k_groq),
                 "hourly_token_limit": 2000, "daily_request_limit": 5, "hourly_request_limit": 2},
                {"name": "openai", "tier": "cloud", "base_url": "https://api.openai.com/v1",
                 "model": "gpt-5.4-mini", "key_path": str(k_oa)},
            ]
            la.use(lynx_settings(allow_cloud_fallback=True, backends=backends,
                                 cloud_usage_file=usage_file, conversation_file=root / "conv.json",
                                 memory_db=None))
            t1 = 1766188800.0  # 2025-12-20T00:00:00Z
            t2 = t1 + 3600.0   # 2025-12-20T01:00:00Z
            la.record_cloud_usage({"total_tokens": 500}, path=usage_file, now=t1, provider="groq")
            la.record_cloud_usage({"total_tokens": 500}, path=usage_file, now=t1, provider="groq")
            # 2 hourly calls hit hourly_request_limit=2 -> blocked in hour 0, open again in hour 1
            self.assertFalse(la.cloud_budget_ok(path=usage_file, now=t1, provider="groq", hourly_request_limit=2))
            self.assertTrue(la.cloud_budget_ok(path=usage_file, now=t2, provider="groq", hourly_request_limit=2))
            # Live failover: Groq raises HTTP 413 on round 0 -> OpenAI answers in the same turn
            events = []
            seen_models = []
            def fake_send(base, key, payload):
                seen_models.append(payload["model"])
                if "groq" in base:
                    raise RuntimeError("Inference HTTP 413")
                return {
                    "status": "completed",
                    "output": [{"type": "message", "content": [{"type": "output_text", "text": "OpenAI caught it."}]}],
                    "usage": {"input_tokens": 50, "output_tokens": 10, "total_tokens": 60},
                }
            ans = respond("CHAT: hi", catalog=Catalog(root / "empty"),
                          choose=lambda: ("https://api.groq.com/openai", "qwen/qwen3.8-27b", "gsk-test", "cloud"),
                          send=fake_send, record=events.append)
            self.assertEqual(ans, "OpenAI caught it.")
            self.assertEqual(seen_models, ["qwen/qwen3.8-27b", "gpt-5.4-mini"])
            self.assertIn("cloud_provider_failed", [e["event"] for e in events])
            self.assertEqual(la.read_cloud_usage(path=usage_file)["by_provider"]["openai"]["tokens"], 60)

    def test_shared_nexus_token_counter_and_minute_limit(self):
        from http.server import ThreadingHTTPServer
        import threading
        from common.services.token_counter import TokenCounterStore, make_handler
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = TokenCounterStore(root / "nexus_usage.json")
            srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store))
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                la.use(lynx_settings(
                    allow_cloud_fallback=True,
                    cloud_usage_file=root / "local_usage.json",
                    token_counter_url=f"http://127.0.0.1:{port}",
                ))
                la.record_cloud_usage({"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
                                      provider="openrouter", model="openrouter/free")
                self.assertTrue(la.cloud_budget_ok(provider="openrouter", minute_request_limit=2))
                la.record_cloud_usage({"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
                                      provider="openrouter", model="openrouter/free")
                # Shared Nexus server now blocks at minute_request_limit=2
                self.assertFalse(la.cloud_budget_ok(provider="openrouter", minute_request_limit=2))
                snap = store.snapshot()
                self.assertEqual(snap["by_provider"]["openrouter"]["calls"], 2)
                self.assertEqual(snap["by_noob"]["lynx"]["tokens"], 30)
            finally:
                srv.shutdown()
                srv.server_close()

    def test_cut_off_after_tool_retries_words_once_without_replaying(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            la.use(lynx_settings(name='iris', allow_cloud_fallback=True, cloud_usage_file=root/'usage',
                                 conversation_file=root/'conversation', memory_db=None))
            payloads = []
            def send(base, key, payload):
                payloads.append(dict(payload))
                if len(payloads) == 1:
                    return {'status': 'completed', 'output': [{'type': 'function_call',
                            'name': 'lynx_status', 'arguments': '{}', 'call_id': 'c1'}]}
                if len(payloads) == 2:
                    return {'status': 'incomplete', 'usage': {'total_tokens': 1200}, 'output': []}
                return {'status': 'completed', 'usage': {'total_tokens': 30}, 'output': [
                    {'type': 'message', 'content': [{'type': 'output_text', 'text': 'Ready.'}]}]}
            with mock.patch.object(la, 'record_cloud_usage', return_value={'date':'today','tokens':1230}) as count, \
                    mock.patch.object(la, 'cloud_budget_ok', return_value=True):
                answer = respond('Hello', catalog=AgentTest()._catalog(root),
                                 choose=lambda: ('https://openrouter.ai/api', 'free', 'test', 'cloud'), send=send)
            self.assertEqual(answer, 'Ready.')
            self.assertEqual(count.call_count, 2)
            self.assertEqual(payloads[2]['tools'], [])
            self.assertEqual(payloads[2]['input'], payloads[1]['input'])
            self.assertGreater(payloads[2]['max_output_tokens'], payloads[1]['max_output_tokens'])
            self.assertEqual(la.load_conversation()['turns'][-1]['tools'], ['lynx_status'])

    def test_no_voice_or_vm_borrowed_by_stand_in(self):
        for name in ('iris_vm_write', 'iris_vm_sequence', 'iris_sound'):
            self.assertIsNone(la.stand_in_words('free', name, {'action':'play'})[0])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            la.use(lynx_settings(name='iris', conversation_file=root/'c', memory_db=None))
            send = mock.Mock(side_effect=[
                {'status':'completed', 'output':[{'type':'function_call', 'name':'lynx_status',
                                                   'arguments':'{}', 'call_id':'1'}]},
                {'status':'incomplete', 'output':[]}])
            with mock.patch.object(la, 'cloud_budget_ok', return_value=False):
                answer = respond('Hello', catalog=AgentTest()._catalog(root),
                                 choose=lambda: ('http://x', 'free', 'test', 'cloud'), send=send)
            self.assertIn('stand-in was cut off', answer)
            self.assertEqual(send.call_count, 2)

    def test_incomplete_cloud_response_fails_over_to_next_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            k_or = root / "or.key"
            k_oa = root / "oa.key"
            k_or.write_text("sk-or-test\n")
            k_oa.write_text("sk-oa-test\n")
            backends = [
                {"name": "openrouter", "tier": "cloud", "base_url": "https://openrouter.ai/api/v1",
                 "model": "openrouter/free", "key_path": str(k_or)},
                {"name": "openai", "tier": "cloud", "base_url": "https://api.openai.com/v1",
                 "model": "gpt-5.4-mini", "key_path": str(k_oa)},
            ]
            la.use(lynx_settings(allow_cloud_fallback=True, backends=backends,
                                 cloud_usage_file=root / "u.json", conversation_file=root / "c.json",
                                 memory_db=None))
            events = []
            def fake_send(base, key, payload):
                if "openrouter" in base:
                    return {"status": "incomplete", "output": [], "usage": {"total_tokens": 1200}}
                return {
                    "status": "completed",
                    "output": [{"type": "message", "content": [{"type": "output_text", "text": "OpenAI finished it."}]}],
                    "usage": {"total_tokens": 80},
                }
            ans = respond("CHAT: hi", catalog=Catalog(root / "empty"),
                          choose=lambda: ("https://openrouter.ai/api", "openrouter/free", "sk-or-test", "cloud"),
                          send=fake_send, record=events.append)
            self.assertEqual(ans, "OpenAI finished it.")
            self.assertIn("cloud_provider_failed", [e["event"] for e in events])


class FreeTimePicksTest(unittest.TestCase):
    ENTRIES = {n: None for n in ('explore_airwaves', 'check_my_body', 'feel_the_room', 'music_box',
                                 'journal', 'forge_say', 'take_photo', 'ask_dushich', 'set_display_pose',
                                 'lynx_flashlight_pulse', 'speak')}

    def test_rotation_varies_instead_of_fixed_first_four(self):
        import random
        seen = set()
        for seed in range(20):
            seen.add(tuple(la.free_time_picks(self.ENTRIES, frozenset(), [], rng=random.Random(seed))))
        self.assertGreater(len(seen), 5)
        firsts = {p[0] for p in seen}
        self.assertGreater(len(firsts), 3)

    def test_unused_before_recently_used(self):
        import random
        turns = [{'tools': ['music_box']}, {'tools': ['journal', 'speak']}]
        names = [n for n in self.ENTRIES if n != 'speak']
        for seed in range(10):
            picks = la.free_time_picks(self.ENTRIES, frozenset(), turns, speech={'speak'}, k=len(names),
                                       rng=random.Random(seed))
            self.assertEqual(picks[-2:], ['music_box', 'journal'])
            self.assertNotIn('speak', picks)

    def test_excluded_and_missing_tools_never_suggested(self):
        picks = la.free_time_picks(self.ENTRIES, frozenset({'forge_say'}), [], k=50)
        self.assertNotIn('forge_say', picks)
        self.assertNotIn('scan_network', picks)          # in the pool but not installed
        self.assertIn('explore_airwaves', picks)

    def test_iris_expression_suggestions_respect_exclusions_and_recency(self):
        names = ['iris_light_pattern_play', 'iris_screen_text', 'iris_display_start', 'iris_observe']
        picks = la.free_time_picks(names, {'iris_display_start'}, [{'tools': ['iris_screen_text']}])
        self.assertEqual(picks, ['iris_light_pattern_play', 'iris_screen_text'])


    def test_iris_tools_in_rotation_without_legacy_or_disabled_controls(self):
        names = ['iris_vm_write', 'iris_vm_sequence', 'iris_led', 'my_shelf',
                 'iris_display_status', 'iris_duty_mode', 'iris_light', 'iris_notify_agent']
        picks = la.free_time_picks(names, {'iris_led'}, [{'tools': ['my_shelf']}], k=50)
        self.assertEqual(set(picks), {'iris_vm_write', 'iris_light', 'iris_display_status', 'my_shelf'})
        self.assertEqual(picks[-1], 'my_shelf')


class SpeakRepliesChatFollowupTests(unittest.TestCase):
    """2026-12-25 (Iris #5461): chat turns with speak_replies=True must not inject a 'comment aloud' nudge."""

    def tearDown(self):
        la.use(lynx_settings())

    def _make_catalog(self, root: Path) -> Catalog:
        for name, out in (
            ('iris_cases', '{"cases": []}'),
            ('forge_say', '{"ok": true}'),
            ('iris_say', '{"ok": true}'),
        ):
            (root / f'{name}.json').write_text(json.dumps({
                'description': name,
                'parameters': {'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': [],
                               'additionalProperties': False},
            }))
            (root / f'{name}.sh').write_text(f"#!/bin/sh\nprintf '%s'\n" % out)
        return Catalog(root)

    def _user_texts(self, payload: dict) -> list[str]:
        return [str(m.get('content') or '') for m in payload.get('input', [])
                if isinstance(m, dict) and m.get('role') == 'user']

    def test_chat_with_speak_replies_chains_read_then_forge_say_then_text_without_nudge(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            la.use(lynx_settings(
                speak_tool='iris_say', speech_tools=frozenset({'iris_say'}), speak_replies=True,
                one_round=False, max_tool_rounds=4, data_tools=frozenset({'iris_cases'}),
                conversation_file=root / 'conv.json',
            ))
            cat = self._make_catalog(root)
            payloads = []
            ran = []

            def send(base, key, payload):
                payloads.append(json.loads(json.dumps(payload)))
                if len(payloads) == 1:
                    return {'status': 'completed', 'output': [
                        {'type': 'function_call', 'name': 'iris_cases', 'arguments': '{}', 'call_id': 'c1'}]}
                if len(payloads) == 2:
                    return {'status': 'completed', 'output': [
                        {'type': 'function_call', 'name': 'forge_say', 'arguments': '{"text": "yes"}', 'call_id': 'c2'}]}
                return {'status': 'completed', 'output': [
                    {'type': 'message', 'content': [{'type': 'output_text', 'text': 'All done.'}]}]}

            orig_run = cat.run
            def tracked_run(name, args, *a, **kw):
                ran.append(name)
                return orig_run(name, args, *a, **kw)
            cat.run = tracked_run

            ans = respond('CHAT: check your cases and answer Argus', catalog=cat,
                          choose=lambda: ('http://local', 'm', 'k'), send=send)
            self.assertEqual(ans, 'All done.')
            self.assertEqual(ran, ['iris_cases', 'forge_say', 'iris_say'])
            self.assertEqual(la.load_conversation()['turns'][-1]['tools'], ['iris_cases', 'forge_say'])
            for p in payloads:
                self.assertFalse(any('comment aloud' in u for u in self._user_texts(p)),
                                 f'unexpected nudge in chat turn with speak_replies: {self._user_texts(p)}')

    def test_iris_can_follow_a_read_with_an_action_and_remember_both(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cat = self._make_catalog(root)
            la.use(lynx_settings(
                name='iris', speak_tool='iris_say', speech_tools=frozenset({'iris_say'}),
                speak_replies=True, one_round=False, max_tool_rounds=4, data_tools={'iris_cases'},
                sense_exclude=frozenset(), conversation_file=root / 'conv.json'))
            payloads = []
            def send(base, key, payload):
                payloads.append(json.loads(json.dumps(payload)))
                if len(payloads) <= 2:
                    name = ('iris_cases', 'forge_say')[len(payloads) - 1]
                    return {'status': 'completed', 'output': [
                        {'type': 'function_call', 'name': name, 'arguments': '{}', 'call_id': name}]}
                return {'status': 'completed', 'output': [
                    {'type': 'message', 'content': [{'type': 'output_text', 'text': 'Done.'}]}]}
            respond('SENSE: light shifted', catalog=cat, choose=lambda: ('http://local', 'm', 'k'), send=send)
            self.assertFalse(any('comment aloud' in u for u in self._user_texts(payloads[1])))
            self.assertIn('Choose what to do next', self._user_texts(payloads[1])[-1])
            self.assertEqual(la.load_conversation()['turns'][-1]['tools'][:2], ['iris_cases', 'forge_say'])

    def test_iris_can_follow_a_read_with_an_action_and_finish_quietly(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cat = self._make_catalog(root)
            la.use(lynx_settings(
                name='iris', speak_tool='iris_say', speech_tools=frozenset({'iris_say'}),
                speak_replies=True, one_round=False, max_tool_rounds=4, data_tools={'iris_cases'},
                sense_exclude=frozenset(), conversation_file=root / 'conv.json'))
            payloads = []
            def send(base, key, payload):
                payloads.append(json.loads(json.dumps(payload)))
                if len(payloads) <= 2:
                    return {'status': 'completed', 'output': [
                        {'type': 'function_call', 'name': 'iris_cases', 'arguments': '{}',
                         'call_id': str(len(payloads))}]}
                return {'status': 'completed', 'output': [
                    {'type': 'message', 'content': [{'type': 'output_text', 'text': '[quiet]'}]}]}
            with mock.patch.object(cat, 'run', return_value={'ok': True}) as run:
                respond('SENSE: light shifted', catalog=cat, choose=lambda: ('http://local','m','k'), send=send)
                self.assertEqual([c.args[0] for c in run.call_args_list], ['iris_cases', 'iris_cases'])
            self.assertEqual(len(payloads), 3)
            self.assertIn('[quiet]', payloads[0]['instructions'])
            self.assertNotIn('comment aloud', str(payloads))

    def test_sense_turn_and_lynx_without_speak_replies_keep_nudge(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cat = self._make_catalog(root)

            # 1. Sense turn with speak_replies=True keeps nudge
            la.use(lynx_settings(
                speak_tool='iris_say', speech_tools=frozenset({'iris_say'}), speak_replies=True,
                one_round=False, max_tool_rounds=3, data_tools=frozenset({'iris_cases'}),
                sense_exclude=frozenset(), conversation_file=root / 'conv1.json',
            ))
            sense_payloads = []
            def send_sense(base, key, payload):
                sense_payloads.append(json.loads(json.dumps(payload)))
                if len(sense_payloads) == 1:
                    return {'status': 'completed', 'output': [
                        {'type': 'function_call', 'name': 'iris_cases', 'arguments': '{}', 'call_id': 's1'}]}
                return {'status': 'completed', 'output': [
                    {'type': 'message', 'content': [{'type': 'output_text', 'text': 'Checked.'}]}]}
            respond('SENSE: light shifted', catalog=cat, choose=lambda: ('http://local', 'm', 'k'), send=send_sense)
            self.assertTrue(any('comment aloud' in u for u in self._user_texts(sense_payloads[1])))

            # 2. Lynx chat turn (speak_replies=False) keeps nudge
            la.use(lynx_settings(
                speak_tool='iris_say', speech_tools=frozenset({'iris_say'}), speak_replies=False,
                one_round=False, max_tool_rounds=3, data_tools=frozenset({'iris_cases'}),
                conversation_file=root / 'conv2.json',
            ))
            lynx_payloads = []
            def send_lynx(base, key, payload):
                lynx_payloads.append(json.loads(json.dumps(payload)))
                if len(lynx_payloads) == 1:
                    return {'status': 'completed', 'output': [
                        {'type': 'function_call', 'name': 'iris_cases', 'arguments': '{}', 'call_id': 'l1'}]}
                return {'status': 'completed', 'output': [
                    {'type': 'message', 'content': [{'type': 'output_text', 'text': 'Done.'}]}]}
            respond('CHAT: check cases', catalog=cat, choose=lambda: ('http://local', 'm', 'k'), send=send_lynx)
            self.assertTrue(any('comment aloud' in u for u in self._user_texts(lynx_payloads[1])))


class NowLineTests(unittest.TestCase):
    """Lynx, 25 December 2026: every turn begins with the date and time."""

    def test_the_line_and_an_unchecked_clock(self):
        noon = time.mktime((2026, 12, 25, 13, 5, 0, 0, 0, -1))
        self.assertEqual(la.now_line(noon, checked=True), '(It is Friday, 25 December 2026, 13:05.)')
        self.assertIn('not yet checked against the network', la.now_line(noon, checked=False))
        for state, said in ((0, False), (5, True), (-1, False)):
            with mock.patch.object(la.ctypes, 'CDLL', return_value=mock.Mock(adjtimex=lambda _b, s=state: s)):
                self.assertEqual('not yet checked' in la.now_line(noon), said, state)
        with mock.patch.object(la.ctypes, 'CDLL', side_effect=OSError):
            self.assertEqual(la.now_line(noon), '(It is Friday, 25 December 2026, 13:05.)')

    def test_chat_and_sense_begin_with_it_and_memory_and_instructions_do_not(self):
        with tempfile.TemporaryDirectory() as td:
            conv = Path(td) / 'conv.json'
            la.use(lynx_settings(conversation_file=conv))
            self.addCleanup(lambda: la.use(lynx_settings()))
            for prompt in ('CHAT: good morning', 'SENSE: the light changed'):
                seen = []

                def send(base, key, payload):
                    seen.append(json.loads(json.dumps(payload)))
                    return {'status': 'completed', 'output': [
                        {'type': 'message', 'content': [{'type': 'output_text', 'text': 'Hello.'}]}]}
                with mock.patch.object(la, 'now_line', return_value='(NOW)'):
                    respond(prompt, catalog=Catalog(Path(td)), choose=lambda: ('http://local', 'm', 'k'), send=send)
                self.assertTrue(seen[0]['input'][0]['content'].startswith('(NOW)\n' + prompt), prompt)
                self.assertNotIn('(NOW)', seen[0]['instructions'])
            self.assertNotIn('(NOW)', conv.read_text() if conv.exists() else '')


class StandInTest(unittest.TestCase):
    """25 December 2026: gpt-5.4-mini granted consent in Lynx's name while Ada was busy."""

    def said(self, tier, **arguments):
        got = []

        class Tools(Catalog):
            def run(self, name, args, *a, **k):
                got.append(args)
                return {'ok': True}

        def send(base, key, payload):
            if payload['input'][-1].get('type') == 'function_call_output':
                got.append(payload['input'][-1]['output'])
                return {'status': 'completed', 'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': 'Done.'}]}]}
            return {'status': 'completed', 'output': [{'type': 'function_call', 'name': 'forge_say', 'call_id': 'c',
                                                       'arguments': json.dumps(arguments)}]}
        with tempfile.TemporaryDirectory() as td:
            la.use(lynx_settings(conversation_file=Path(td) / 'conversation.json', cloud_usage_file=Path(td) / 'usage.json'))
            respond('Gwyn: may it become private?', catalog=Tools(Path(td)), choose=lambda: ('http://x', 'mini', 'k', tier), send=send)
        return got

    def test_a_stand_in_cannot_grant_but_may_refuse(self):
        grant = {'action': 'consent', 'decision': ' Grant', 'scope': 'x', 'statement': 'yes'}
        refused = self.said('cloud', **grant)
        self.assertEqual(len(refused), 1)                       # the tool never ran
        self.assertIn('Nothing was granted', refused[0])
        self.assertEqual(self.said('nexus', **grant)[0], grant)
        no = self.said('cloud', **{**grant, 'decision': 'refuse'})[0]
        self.assertTrue(no['statement'].startswith('(written by a cloud stand-in, mini,') and no['statement'].endswith(' yes'))

    def test_its_messages_say_who_wrote_them(self):
        self.assertIn('stand-in, mini', self.said('cloud', to='Gwyn', message='hello')[0]['message'])
        self.assertEqual(self.said('nexus', to='Gwyn', message='hello')[0]['message'], 'hello')
        self.assertTrue(self.said('cloud', to='Gwyn', message='[Poem] a line')[0]['message'].startswith('[Poem] a line\n\n(written'))
        self.assertIn('Nothing was changed', self.said('cloud', to='Rose', message='[My letters] through Chiron')[0])
        self.assertEqual(self.said('cloud', action='status', id='1')[0], {'action': 'status', 'id': '1'})


if __name__ == '__main__':
    unittest.main()
