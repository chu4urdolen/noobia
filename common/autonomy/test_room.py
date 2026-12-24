"""The room, tried from inside: can code get out, look around, take the key, or stay too long?"""
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from room import Brain, Room, missing  # noqa: E402

KEY = "the-secret-key"


def works() -> bool:
    if missing():
        return False
    with tempfile.TemporaryDirectory() as d:
        return Room(d).run(["true"], limit_s=10).code == 0


@unittest.skipUnless(works(), "no bubblewrap or no systemd user session here")
class RoomTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.ws = Path(self.dir.name) / "work"
        self.ws.mkdir()
        self.secret = Path(self.dir.name) / "secret"
        self.secret.write_text(KEY)

    def sh(self, script, room=None, **kw):
        return (room or Room(self.ws)).run(["sh", "-c", script], limit_s=kw.pop("limit_s", 20), **kw)

    def test_it_can_work_in_its_workspace(self):
        got = self.sh("echo hello > a.txt; cat a.txt; python3 -c 'print(6*7)'")
        self.assertEqual((got.code, got.output, got.ended), (0, "hello\n42\n", None))
        self.assertEqual((self.ws / "a.txt").read_text(), "hello\n")

    def test_it_sees_nothing_else(self):
        os.environ["ROOM_TEST_KEY"] = KEY
        self.addCleanup(os.environ.pop, "ROOM_TEST_KEY")
        (self.ws / "link").symlink_to(self.secret)
        got = self.sh(f"cat {self.secret} link; ls /noobia /run /root /sys /var /boot /mnt; ls /home /etc; env; ps ax 2>/dev/null | wc -l; cat /proc/*/environ")
        self.assertNotIn(KEY, got.output)
        for place in ("/noobia", "/run", "/root", "/sys", "/var", "/boot", "/mnt"):
            self.assertRegex(got.output, f"{place}'?: No such file|{place}': No such")
        self.assertIn("\nroom\n", "\n" + got.output)

    def test_it_cannot_write_to_the_system_or_become_root(self):
        got = self.sh("touch /usr/bin/x /usr/x; sudo -n id; mount -t tmpfs none /usr; echo done")
        self.assertIn("Read-only file system", got.output)
        self.assertNotIn("uid=0", got.output)
        self.assertFalse(Path("/usr/bin/x").exists())

    def test_there_is_no_network(self):
        got = self.sh("python3 - <<'P'\nimport socket\nfor a in (('127.0.0.1',22),('192.168.100.106',8080),('1.1.1.1',443)):\n"
                      " try:\n  socket.create_connection(a,3); print('OPEN',a)\n except OSError as e: print('closed')\nP")
        self.assertEqual(got.output.split(), ["closed"] * 3)

    def test_the_git_configuration_cannot_be_changed(self):
        subprocess.run(["git", "init", "-q", str(self.ws)], check=True)
        before = (self.ws / ".git/config").read_text()
        got = self.sh("echo x >> .git/config; echo x > .git/hooks/pre-commit; mv .git old; rm -rf .git; echo done")
        self.assertIn("done", got.output)
        self.assertEqual((self.ws / ".git/config").read_text(), before)
        self.assertFalse((self.ws / ".git/hooks/pre-commit").exists())
        self.assertFalse((self.ws / "old").exists())

    def test_the_mind_can_be_asked_and_the_key_stays_outside(self):
        seen = []

        class Mind(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                seen.append((self.path, self.headers["Authorization"], self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"a thought")

        mind = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Mind)
        threading.Thread(target=mind.serve_forever, daemon=True).start()
        self.addCleanup(mind.shutdown)
        subprocess.run(["git", "init", "-q", str(self.ws)], check=True)
        brain = Brain(f"http://127.0.0.1:{mind.server_port}", KEY)
        got = self.sh("python3 - <<'P'\nimport urllib.request as u\nb='http://127.0.0.1:8080'\n"
                      "print(u.urlopen(u.Request(b+'/v1/responses',data=b'{}',headers={'Authorization':'Bearer mine'})).read())\n"
                      "for p,d in (('/health',None),('/v1/responses',None),('/v1/other',b'{}'),('/v1/responses/../other',b'{}')):\n"
                      " try: u.urlopen(b+p,data=d); print('PASSED',p)\n except Exception as e: print(e.code)\nP\nenv; cat /proc/*/environ", Room(self.ws, brain=brain))
        self.assertTrue(got.output.startswith("b'a thought'\n403\n403\n403\n403\n"), got.output[:300])
        self.assertNotIn(KEY, got.output)
        self.assertEqual(seen, [("/v1/responses", "Bearer " + KEY, b"{}")])
        self.assertEqual((brain.asked, brain.refused), (1, 4))

    def test_only_a_few_questions_at_once(self):
        now, most, lock = [0], [0], threading.Lock()

        class Mind(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                with lock:
                    now[0] += 1
                    most[0] = max(most[0], now[0])
                time.sleep(0.2)
                with lock:
                    now[0] -= 1
                self.send_response(200)
                self.end_headers()

        mind = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Mind)
        threading.Thread(target=mind.serve_forever, daemon=True).start()
        self.addCleanup(mind.server_close)
        self.addCleanup(mind.shutdown)
        subprocess.run(["git", "init", "-q", str(self.ws)], check=True)
        brain = Brain(f"http://127.0.0.1:{mind.server_port}", KEY)
        self.sh("python3 - <<'P'\nimport threading,urllib.request as u\n"
                "t=[threading.Thread(target=lambda:u.urlopen('http://127.0.0.1:8080/v1/responses',data=b'{}').read()) for _ in range(12)]\n"
                "[x.start() for x in t]; [x.join() for x in t]\nP", Room(self.ws, brain=brain))
        self.assertEqual((brain.asked, most[0]), (12, 4))

    def test_it_ends_in_time_with_everything_it_started(self):
        mark = f"31{os.getpid()}"
        began = time.monotonic()
        got = self.sh(f"setsid nohup sleep {mark} & sleep {mark}", limit_s=1.5)
        self.assertIn("1.5 s limit", got.ended)
        self.assertLess(time.monotonic() - began, 6)
        time.sleep(0.3)
        self.assertEqual(subprocess.run(["pgrep", "-f", f"sleep {mark}"], capture_output=True).stdout, b"")

    def test_it_can_be_stopped(self):
        began = time.monotonic()
        got = self.sh("sleep 60", stop=lambda: time.monotonic() - began > 1)
        self.assertEqual((got.code, got.ended), (124, "stopped on request"))

    def test_limits(self):
        few = Room(self.ws, processes=20)
        self.assertRegex(self.sh("for i in $(seq 40); do sleep 3 & done; echo end", few).output, "(?i)fork|resource")
        got = self.sh("python3 -c 'x=bytearray(400*2**20)'", Room(self.ws, memory_mb=200))
        self.assertIn("MemoryError", got.output)
        # several processes, each below the limit, together above it
        got = self.sh("for i in 1 2 3 4; do python3 -c 'import time; x=bytearray(b\"1\")*(100*2**20); time.sleep(20)' & done; wait", Room(self.ws, memory_mb=250))
        self.assertIn("memory", got.ended or "")
        self.assertNotEqual(self.sh("head -c 9000000 /dev/zero > big", Room(self.ws, file_mb=5)).code, 0)
        (self.ws / "big").unlink()
        got = self.sh("for i in 1 2 3 4 5; do head -c 4000000 /dev/zero > f$i; done; sleep 20", Room(self.ws, workspace_mb=10))
        self.assertIn("workspace", got.ended or "")


if __name__ == "__main__":
    unittest.main()
