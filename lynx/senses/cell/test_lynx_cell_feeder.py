"""The feeder against a pretend modem on a pseudo-terminal."""

import json
import os
import sys
import tempfile
import threading
import tty
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lynx_cell_feeder as feeder
import lynx_sense_cell as sense

REPLIES = {"AT+CEREG?": "+CEREG: 0,1", "AT+COPS?": '+COPS: 0,2,"28403",7', "AT+CSQ": "+CSQ: 26,99",
           "AT+CESQ": "+CESQ: 99,99,255,255,20,46"}


class FeederTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        d = Path(self.dir.name)
        self.boot, self.out, self.status = d / "boot", d / "cell.json", d / "status.json"
        self.boot.write_text("md1:4 | md2:n/a")
        self.seen = []

    def modem(self, answers=True):
        master, slave = os.openpty()
        tty.setraw(slave)
        self.addCleanup(os.close, slave)

        def serve():
            buf = b""
            try:
                while True:
                    buf += os.read(master, 256)
                    while b"\r\n" in buf:
                        q, buf = buf.split(b"\r\n", 1)
                        q = q.decode()
                        self.seen.append(q)
                        tail = f"\r\n{REPLIES[q]}\r\n\r\nOK\r\n" if answers else ""
                        os.write(master, f"{q}\r\n{tail}".encode())
            except OSError:
                pass
        threading.Thread(target=serve, daemon=True).start()
        return Path(os.ttyname(slave))

    def once(self, tty_path):
        return feeder.once(tty_path, self.boot, self.out, self.status, reply_s=0.6)

    def test_readings_reach_the_sense(self):
        self.assertEqual(self.once(self.modem())["state"], "ok")
        cell = json.loads(self.out.read_text())
        self.assertEqual((cell["registration"], cell["operator"], cell["rat"]), ("registered", "Vivacom", "LTE"))
        self.assertEqual(cell["serving"], {"rssi": -61, "rsrq": -10.0, "rsrp": -95})
        self.assertEqual(self.seen, list(feeder.QUESTIONS))
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o600)
        _, state = sense.detect_cell({}, {"cell": sense.read_fresh(self.out, cell["t"]), "gnss": None, "bytes": 0},
                                     cell["t"])
        self.assertEqual((state["source"], state["registration"], state["rsrp_band"]),
                         ("cell.json", "registered", "fair"))

    def test_silent_modem_gets_one_question_and_no_reading(self):
        result = self.once(self.modem(answers=False))
        self.assertEqual(result["state"], "stuck")
        self.assertEqual(self.seen, ["AT+CEREG?"])
        self.assertFalse(self.out.exists())

    def test_modem_off_is_left_alone(self):
        self.boot.write_text("md1:0")
        self.assertEqual(self.once(Path("/nonexistent"))["state"], "off")

    def test_only_questions_are_allowed(self):
        self.assertTrue(all(q.endswith("?") or q in ("AT+CSQ", "AT+CESQ") for q in feeder.QUESTIONS))
        with self.assertRaises(ValueError):
            feeder.ask(-1, "AT+CFUN=1")

    def test_unknown_values_are_left_out(self):
        cell = feeder.parse({"AT+CSQ": ["+CSQ: 99,99", "OK"], "AT+CESQ": ["+CESQ: 99,99,255,255,255,255", "OK"]}, 5)
        self.assertEqual(cell, {"t": 5})


if __name__ == "__main__":
    unittest.main()
