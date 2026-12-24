"""rose-talk against a stand-in for Rose's chat socket; a stand-in `ssh` runs the bridge here."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import talk  # noqa: E402


class TalkTests(unittest.TestCase):
    def test_messages_go_whole_and_answers_come_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            got, path = [], f'{tmp}/s'
            server = socket.socket(socket.AF_UNIX)
            server.bind(path)
            server.listen(1)

            def rose():
                conn, _ = server.accept()
                for raw in conn.makefile():
                    item = json.loads(raw)
                    got.append(item)
                    if item['type'] == 'submit':
                        for event in ({'type': 'input', 'source': 'keyboard', 'text': item['text']},
                                      {'type': 'reply', 'text': 'I am here.'}):
                            conn.sendall((json.dumps(event) + '\n').encode())
            threading.Thread(target=rose, daemon=True).start()
            ssh = Path(tmp, 'ssh')
            ssh.write_text('#!/bin/sh\nfor last; do :; done\nexec sh -c "$last"\n')
            ssh.chmod(0o755)
            run = subprocess.Popen([sys.executable, str(HERE / 'talk.py')], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                   env={**os.environ, 'PATH': f"{tmp}:{os.environ['PATH']}", 'ROSE_CHAT_SOCKET': path})
            for words in ('Good evening,\nRose.\n', '/invite\n', '/wrong\n', '/stop\n', '/quit\n'):
                run.stdin.write(words)
                run.stdin.flush()
                time.sleep(0.8)
            out = run.communicate(timeout=10)[0]
        self.assertEqual([g['type'] for g in got], ['subscribe', 'submit', 'submit', 'cancel'])
        self.assertEqual(got[1]['text'], 'Good evening,\nRose.')
        self.assertEqual(got[2]['text'], talk.invitation())
        self.assertEqual(out.count('Rose: I am here.'), 2)
        self.assertNotIn('[keyboard]', out)        # his own words are not shown twice

    def test_the_invitation_fits_her_inbox_and_leaves_out_toms_lines(self):
        words = talk.invitation()
        self.assertTrue(500 < len(words) <= 8000)
        self.assertTrue(words.endswith('Welcome home.'))


class MemoryRetryTests(unittest.TestCase):
    """Syra's network comes a few seconds after Rose: her mind at home is asked again soon, any other trouble later."""
    def pauses(self, problem):
        import types
        from unittest import mock
        import server

        class Stop(BaseException):
            pass
        waits = []

        def sleep(seconds):
            waits.append(seconds)
            if len(waits) == 2:
                raise Stop
        step = mock.Mock(side_effect=[problem, None])
        lifestory, waking = types.ModuleType('lifestory'), types.ModuleType('waking')
        lifestory.LifeStory, waking.Waking = mock.Mock(), mock.Mock(return_value=mock.Mock(step=step))
        app = types.SimpleNamespace(log=mock.Mock(), conversation=mock.Mock(last_one=None), last_turn=-1000.0, busy=False,
                                    inbox=mock.Mock(open_count=mock.Mock(return_value=0)))
        with mock.patch.dict(sys.modules, lifestory=lifestory, waking=waking), mock.patch.object(server.time, 'sleep', sleep), \
                mock.patch.object(server, 'OWN_REST', mock.Mock(exists=lambda: False)), mock.patch('builtins.print'):
            with self.assertRaises(Stop):
                server.App.continuity(app)
        self.assertEqual(step.call_count, 2)
        return waits

    def test_no_network_yet_is_tried_again_soon(self):
        import core
        self.assertEqual(self.pauses(core.BackendUnavailable('no route')), [30, 300])

    def test_other_trouble_waits_longer_and_does_not_end_it(self):
        self.assertEqual(self.pauses(ValueError('an empty draft')), [300, 300])


if __name__ == '__main__':
    unittest.main()
