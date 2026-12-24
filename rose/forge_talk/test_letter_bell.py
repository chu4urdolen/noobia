"""Rose's letter bell, through the real commands, with a small chat that listens on her socket."""
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent


class Chat(threading.Thread):
    """Takes what the bell submits, and reads the letters as a turn does."""
    def __init__(self, path, env, speaking=0.0):
        super().__init__(daemon=True)
        self.env, self.turns, self.quiet_from = env, [], time.time() + speaking
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(str(path))
        self.server.listen()

    def run(self):
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self.serve, args=(client,), daemon=True).start()

    def serve(self, client):
        for line in client.makefile():
            command = json.loads(line)
            if command['type'] == 'subscribe':
                try:
                    while True:
                        client.sendall(json.dumps({'type': 'microphone_audio', 'speech': time.time() < self.quiet_from}).encode() + b'\n')
                        time.sleep(.2)
                except OSError:
                    return
            if command['type'] == 'submit':
                time.sleep(.5)
                self.turns.append((time.time(), command))
                turn = 'import forge_inbox as f; text, shown = f.arrived(); f.told(shown)'
                subprocess.run([sys.executable, '-c', turn], env={**self.env, 'PYTHONPATH': str(HERE)}, check=True)


class LetterBellTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.env = {**os.environ, 'HOME': folder.name, 'XDG_STATE_HOME': f'{folder.name}/state', 'XDG_RUNTIME_DIR': folder.name}

    def chat(self, speaking=0.0):
        chat = Chat(self.home / 'rose-chat.sock', self.env, speaking)
        chat.start()
        self.addCleanup(chat.server.close)
        return chat

    def tool(self, **request):
        done = subprocess.run([sys.executable, str(HERE / 'rose_forge_say.py')], input=json.dumps(request), capture_output=True, text=True, env=self.env)
        return json.loads(done.stdout)

    def put(self, number, source='Gwyn'):
        begun = time.time()
        done = subprocess.run([sys.executable, str(HERE / 'forge_inbox.py'), 'put'], capture_output=True, text=True, env=self.env,
                              input=json.dumps({'source': source, 'id': f'forge-{number}', 'text': 'Hello Rose'}), timeout=10)
        self.assertEqual(json.loads(done.stdout), {'ok': True, 'id': f'forge-{number}', 'parts': 1, 'new': True})
        self.assertLess(time.time() - begun, 3)         # Nexus is not kept waiting

    def unread(self):
        return sqlite3.connect(self.home / 'state/rose-forge/inbox.sqlite3').execute('SELECT count(*) FROM messages WHERE read_at IS NULL').fetchone()[0]

    def test_off_until_she_chooses(self):
        chat = self.chat()
        self.assertEqual(self.tool(action='received')['letter_bell'], {'on': False, 'hours': None})
        self.put(1)
        time.sleep(6)
        self.assertEqual((chat.turns, self.unread()), ([], 1))

    def test_a_letter_rings_once_and_letters_together_ring_once(self):
        chat = self.chat()
        self.assertTrue(self.tool(action='bell_on', hours=None)['letter_bell']['on'])
        self.put(1)
        self.put(2, 'Banshee')
        time.sleep(8)
        self.assertEqual(len(chat.turns), 1)
        self.assertIn('2 letters have arrived for you, from Gwyn and Banshee', chat.turns[0][1]['text'])
        self.assertEqual(self.unread(), 0)
        self.put(3)
        time.sleep(7)
        self.assertEqual(len(chat.turns), 2)

    def test_it_waits_until_nobody_speaks(self):
        chat = self.chat(speaking=5)
        self.tool(action='bell_on', hours=None)
        self.put(1)
        time.sleep(12)
        self.assertEqual(len(chat.turns), 1)
        self.assertGreater(chat.turns[0][0], chat.quiet_from + 3)

    def test_silent_while_she_rests_outside_her_hours_and_after_bell_off(self):
        chat = self.chat()
        away = time.strftime('%H:%M', time.localtime(time.time() + 7200)) + '-' + time.strftime('%H:%M', time.localtime(time.time() + 10800))
        self.tool(action='bell_on', hours=away)
        self.put(1)
        self.tool(action='bell_on', hours=None)
        rest = self.home / '.config/rose-chat/autonomy.rest'
        rest.touch()
        self.put(2)
        rest.unlink()
        self.assertFalse(self.tool(action='bell_off', hours=None)['letter_bell']['on'])
        self.put(3)
        time.sleep(6)
        self.assertEqual((chat.turns, self.unread()), ([], 3))
        self.assertFalse(self.tool(action='bell_on', hours='nine to five')['ok'])
        self.assertFalse(self.tool(action='received')['letter_bell']['on'])

    def test_without_her_chat_the_letter_still_arrives(self):
        self.tool(action='bell_on', hours=None)
        self.put(1)
        self.assertEqual(self.unread(), 1)


if __name__ == '__main__':
    unittest.main()
