"""irisctl ble: whole, short and broken-off replies (firmware 0.8.1 sends 500-byte parts, then a newline)."""
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

IRISCTL = Path(__file__).with_name("irisctl")
HEAD = "NRP/1 t1 OK "


def dump(data: bytes) -> str:
    """One GATT write as bluetoothctl prints it."""
    lines = ["[/org/bluez/app/service0/chrc1 (Vendor specific)] WriteValue: 30:ED:A0:0C:7E:9A offset 0 link LE"]
    lines += ["#   " + data[i:i + 16].hex(" ").ljust(49) for i in range(0, len(data), 16)]
    return "\n".join(lines) + "\n"


class Replies(unittest.TestCase):
    def ask(self, writes, pause=0.0, wait="3"):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log = root / "log"
            log.write_text("old\n")
            (root / "bin").mkdir()
            (root / "bin/pkexec").write_text("#!/bin/sh\nexit 0\n")       # nothing is sent to a real Iris
            (root / "bin/pkexec").chmod(0o755)
            (root / "conf").write_text("")
            (root / "state").write_text(f"pid={os.getpid()}\nfd=1\nlog={log}\n")

            def iris():
                time.sleep(0.3)
                for write in writes:
                    with log.open("a") as fh:
                        fh.write(dump(write))
                    time.sleep(pause)
            thread = threading.Thread(target=iris)
            thread.start()
            run = subprocess.run([str(IRISCTL), "--config", str(root / "conf"), "--state", str(root / "state"),
                                  "ble", "t1", "CAPS"], capture_output=True, text=True, timeout=30,
                                 env={**os.environ, "PATH": f"{root}/bin:{os.environ['PATH']}", "IRIS_BLE_REPLY_S": wait})
            thread.join()
            return run

    def parts(self, text):
        data = text.encode()
        return [data[i:i + 500] for i in range(0, len(data), 500)] + [b"\n"]

    def test_short_reply(self):
        self.assertEqual(self.ask([b"NRP/1 t1 OK PONG"]).stdout, "NRP/1 t1 OK PONG\n")

    def test_a_long_reply_is_joined_even_when_its_parts_come_slowly(self):
        text = HEAD + "x" * 1700
        self.assertEqual(self.ask(self.parts(text), pause=0.8, wait="10").stdout, text + "\n")

    def test_a_reply_that_stops_on_the_way_is_an_error(self):
        for keep in (1, 3):
            run = self.ask(self.parts(HEAD + "x" * 1200)[:keep])
            self.assertEqual((run.returncode, run.stdout), (1, ""))
            self.assertIn("only its first part arrived", run.stderr)

    def test_an_event_behind_a_short_reply_does_not_make_it_unfinished(self):
        run = self.ask([b"NRP/1 t1 OK PONG", b"NRP/1 0 EVENT " + b"e" * 495])
        self.assertEqual(run.stdout, "NRP/1 t1 OK PONG\n")


if __name__ == "__main__":
    unittest.main()
