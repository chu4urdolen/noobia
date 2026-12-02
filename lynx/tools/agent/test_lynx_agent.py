import json
from pathlib import Path
import tempfile
import unittest

from lynx_agent import Catalog, respond


class AgentTest(unittest.TestCase):
    """These cases exercise the direct (root) tool path. Since 5a36693 an
    unprivileged agent always goes through the broker (fail closed), and the
    tests run as an ordinary user on Nexus, so they run as root here."""

    def setUp(self):
        from unittest import mock
        import lynx_agent
        patcher = mock.patch.object(lynx_agent.os, "geteuid", lambda: 0)
        patcher.start()
        self.addCleanup(patcher.stop)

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
        (root / 'lynx_speech.json').write_text(json.dumps({
            'description': 'Speak', 'parameters': {'type': 'object', 'properties': {
                'text': {'type': 'string'}}, 'required': ['text'], 'additionalProperties': False}}))
        (root / 'lynx_speech.sh').write_text('#!/bin/sh\nprintf "said\\n"\n')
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
            return {'status': 'completed', 'output': [{'type': 'function_call', 'name': 'lynx_speech',
                                                       'arguments': '{"text": "Hi."}', 'call_id': 'c1'}]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = self._catalog(root)
            for name, out in (('lynx_speech', 'said'), ('lynx_media_play', 'played'),
                              ('lynx_media_catalog', '{"sounds": ["chime"], "images": ["02_talking"]}')):
                (root / f'{name}.json').write_text(json.dumps({'description': name, 'parameters': {
                    'type': 'object', 'properties': {'text': {'type': 'string'}}, 'required': [],
                    'additionalProperties': False}}))
                (root / f'{name}.sh').write_text("#!/bin/sh\nprintf '%s'\n" % out)
            self.assertEqual(respond('SENSE: You see a cat.', catalog=catalog,
                                     choose=lambda: ('http://local', 'model', 'secret'), send=send), 'Hi.')
        tools = {t['name']: t for t in payloads[0]['tools']}
        self.assertEqual(set(tools), {'lynx_speech', 'lynx_media_play'}, "status/catalog not offered")
        self.assertIn('chime', tools['lynx_media_play']['description'])
        self.assertIn('02_talking', tools['lynx_media_play']['description'])

    def test_one_call_answer_is_what_she_said(self):
        from lynx_agent import one_round_answer
        calls = [{'name': 'lynx_haptic_pulse', 'arguments': '{}'},
                 {'name': 'lynx_speech', 'arguments': '{"text": "I hear you."}'}]
        self.assertEqual(one_round_answer([], calls), 'I hear you.')
        self.assertEqual(one_round_answer([], calls[:1]), '(lynx_haptic_pulse)')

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
            self.assertIn('lynx_speech', [t['name'] for t in payloads[0]['tools']])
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

    def test_instructions_invite_self_expression(self):
        from lynx_agent import INSTRUCTIONS
        for phrase in ('decide how to express yourself', 'one or two short sentences',
                       'at least one tool'):
            self.assertIn(phrase, INSTRUCTIONS)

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
            self.assertIn('Scouting my cellular airspace', ans)

    def test_persistent_conversation_memory_with_context_shifting(self):
        import lynx_agent as la
        with tempfile.TemporaryDirectory() as directory:
            mem_file = Path(directory) / 'conversation.json'
            orig_mem = la.CONVERSATION_FILE
            la.CONVERSATION_FILE = mem_file
            try:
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
                self.assertEqual(seen_payloads[0]['input'][0]['content'], 'CHAT: What did we just talk about?')

                # 2b. Air capture SENSE prompt attaches full pcap report
                rep_file = Path(directory) / 'air_capture_report.txt'
                rep_file.write_text('[1] 192.168.100.106.44994 > 192.168.100.107.2222: tcp 42\n * Ch 6 SSID: NOOBIA\n')
                orig_rep = la.AIR_CAPTURE_REPORT
                la.AIR_CAPTURE_REPORT = rep_file
                try:
                    seen_payloads.clear()
                    respond('SENSE: Air traffic capture on any captured 60 packets.', catalog=catalog,
                            choose=lambda: ('http://local', 'qwen', 'k'), send=capture_send)
                    self.assertIn('FULL PCAP & AIRSPACE DATA', seen_payloads[0]['input'][0]['content'])
                    self.assertIn('192.168.100.106.44994 > 192.168.100.107.2222', seen_payloads[0]['input'][0]['content'])
                finally:
                    la.AIR_CAPTURE_REPORT = orig_rep

                # 3. Fallback deterministic compaction when LLM fails
                def failing_send(base, key, payload):
                    raise RuntimeError('ollama busy')
                fb = la._summarize_shift('Earlier summary.', [{'prompt': 'P1', 'reply': 'R1'}],
                                         'http://local', 'qwen', 'k', failing_send)
                self.assertIn('Earlier summary.', fb)
                self.assertIn('P1', fb)
                self.assertIn('R1', fb)
            finally:
                la.CONVERSATION_FILE = orig_mem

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
        from common.autonomy.tool_registry import install_tool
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


if __name__ == '__main__':
    unittest.main()
