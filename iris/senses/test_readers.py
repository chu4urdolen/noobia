"""Offline tests for Iris-1 sensekit readers over a local AF_UNIX NRP broker."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest

NOOBIA = Path(__file__).resolve().parents[2]
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from iris.senses import readers  # noqa: E402


class FakeUnixBroker:
    """Minimal AF_UNIX NRP/1 broker for testing command replies and SUBSCRIBE streams."""

    def __init__(self, sock_path: Path, replies: dict[str, str], events: list[str] | None = None):
        self.sock_path = sock_path
        self.replies = dict(replies)
        self.events = list(events or [])
        self.stop_event = threading.Event()
        self.seen_commands: list[str] = []
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(str(sock_path))
        self._sock.listen(8)
        self._sock.settimeout(0.2)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self.stop_event.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket) -> None:
        with conn:
            conn.settimeout(2.0)
            data = conn.recv(4096).decode("utf-8", "replace").strip()
            if not data:
                return
            self.seen_commands.append(data)
            if data.startswith("SUBSCRIBE"):
                for ev in self.events:
                    conn.sendall((ev + "\n").encode("utf-8"))
                return
            parts = data.split(" ", 2)
            if len(parts) != 3 or parts[0] != "NRP/1":
                conn.sendall(b"NRP/1 0 ERR bad_frame\n")
                return
            req_id, cmd = parts[1], parts[2]
            reply = self.replies.get(cmd, "ERR unknown_command")
            conn.sendall(f"NRP/1 {req_id} {reply}\n".encode("utf-8"))

    def close(self) -> None:
        self.stop_event.set()
        try:
            self._sock.close()
        except OSError:
            pass
        self._thread.join(timeout=2.0)
        if self.sock_path.exists():
            self.sock_path.unlink()


class IrisSensekitReadersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="iris-readers-"))
        self.sock_path = self.tmp / "nrp.sock"
        self.state_dir = self.tmp / "state"
        self.state_dir.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_env_sense_bands_hysteresis_and_deltas(self):
        replies = {
            "CALL LIGHT_READ": "OK raw=300",
            "CALL TEMP_HUMIDITY_READ 0": "OK value=220 detail=temperature_c=22.0 humidity_pct=45",
            "CALL ULTRASONIC_READ 3 30000": "OK value=1800 detail=distance_mm=1800",
        }
        broker = FakeUnixBroker(self.sock_path, replies)
        try:
            cli = readers.NrpBrokerClient(str(self.sock_path))
            sense = readers.IrisEnvironmentSense(cli)
            sf = str(self.state_dir / "iris_env.json")

            # Baseline observation: initializes state without spurious transitions.
            res1, rc1 = sense.run(state_file=sf, now=1000.0)
            self.assertEqual(rc1, 0)
            self.assertEqual(res1["emitted"], [])

            # Small jitter within light hysteresis (300 -> 450, boundary 400 + 120) stays dark.
            broker.replies["CALL LIGHT_READ"] = "OK raw=450"
            res2, rc2 = sense.run(state_file=sf, now=1010.0)
            self.assertEqual(rc2, 0)
            self.assertEqual(res2["emitted"], [])

            # Real shift: dark -> bright, sustained far -> near, temp +2.0C, humidity +10%.
            broker.replies["CALL LIGHT_READ"] = "OK raw=3200"
            broker.replies["CALL ULTRASONIC_READ 3 30000"] = "OK value=250 detail=distance_mm=250"
            broker.replies["CALL TEMP_HUMIDITY_READ 0"] = "OK value=240 detail=temperature_c=24.0 humidity_pct=55"
            all_emitted: list[str] = []
            for step in range(4):
                res_s, rc_s = sense.run(state_file=sf, now=1050.0 + step * 5.0)
                self.assertEqual(rc_s, 0)
                all_emitted.extend(res_s["emitted"])
            joined = "\n".join(all_emitted)
            self.assertIn("iris_env light_change", joined)
            self.assertIn("iris_env proximity_change", joined)
            self.assertIn("iris_env temp_shift", joined)
            self.assertIn("iris_env humidity_shift", joined)
            self.assertIn("CALL TEMP_HUMIDITY_READ 0", " ".join(broker.seen_commands))
            self.assertIn("CALL ULTRASONIC_READ 3 30000", " ".join(broker.seen_commands))
        finally:
            broker.close()

    def test_ultrasonic_glitch_rejected_by_median_and_debounce(self):
        replies = {
            "CALL LIGHT_READ": "OK raw=300",
            "CALL TEMP_HUMIDITY_READ 0": "OK value=220 detail=temperature_c=22.0 humidity_pct=45",
            "CALL ULTRASONIC_READ 3 30000": "OK value=1800 detail=distance_mm=1800",
        }
        broker = FakeUnixBroker(self.sock_path, replies)
        try:
            cli = readers.NrpBrokerClient(str(self.sock_path))
            sense = readers.IrisEnvironmentSense(cli)
            sf = str(self.state_dir / "iris_env_glitch.json")

            # Establish steady far baseline (~180 cm)
            for i in range(3):
                res, rc = sense.run(state_file=sf, now=1000.0 + i * 5.0)
                self.assertEqual(rc, 0)
                self.assertEqual(res["emitted"], [])

            # Single-sample echo glitches (16.5 cm, 2.9 cm) amid far readings must NOT fire
            for idx, dist_mm in enumerate([165, 1740, 29, 1750, 231, 1760]):
                broker.replies["CALL ULTRASONIC_READ 3 30000"] = f"OK value={dist_mm} detail=distance_mm={dist_mm}"
                res, rc = sense.run(state_file=sf, now=1020.0 + idx * 5.0)
                self.assertEqual(rc, 0)
                self.assertEqual(res["emitted"], [], f"spurious emit on glitch {dist_mm}mm")

            # Sustained real presence (~25 cm) across the median window + 2-read debounce DOES fire once
            broker.replies["CALL ULTRASONIC_READ 3 30000"] = "OK value=250 detail=distance_mm=250"
            fired: list[str] = []
            for idx in range(5):
                res, rc = sense.run(state_file=sf, now=1100.0 + idx * 5.0)
                self.assertEqual(rc, 0)
                fired.extend(res["emitted"])
            self.assertEqual(len(fired), 1)
            self.assertIn("iris_env proximity_change", fired[0])
            self.assertIn("to=near", fired[0])
        finally:
            broker.close()

    def test_sound_sense_reads_the_firmware_value_field(self):
        # The live ESP32 answers MIC_LEVEL with value= (2026-12-13); the sense
        # once read only rms=, so it never saw a level and never fired.
        replies = {"CALL MIC_LEVEL": "OK value=47 detail=rms=47"}
        broker = FakeUnixBroker(self.sock_path, replies)
        try:
            cli = readers.NrpBrokerClient(str(self.sock_path))
            sense = readers.IrisSoundSense(cli)
            self.assertEqual(sense.observe().get("rms"), 47.0)
            sf = str(self.state_dir / "iris_sound.json")
            sense.run(state_file=sf, now=2000.0)
            broker.replies["CALL MIC_LEVEL"] = "OK value=2200 detail=rms=2200"
            res, rc = sense.run(state_file=sf, now=2020.0)
            self.assertEqual(rc, 0)
            self.assertIn("to=loud", res["emitted"][0])
        finally:
            broker.close()

    def test_sound_sense_does_not_hear_her_own_speaker(self):
        import fcntl
        replies = {"CALL MIC_LEVEL": "OK value=2200 detail=rms=2200"}
        broker = FakeUnixBroker(self.sock_path, replies)
        lock = self.state_dir / "say.lock"
        t = [100.0]
        try:
            cli = readers.NrpBrokerClient(str(self.sock_path))
            sense = readers.IrisSoundSense(cli, clock=lambda: t[0])
            sense.SAY_LOCK = lock
            self.assertEqual(sense.observe().get("rms"), 2200.0)      # speaker idle: she hears the room
            with open(lock, "a") as fh:
                fcntl.flock(fh, fcntl.LOCK_EX)                         # her speaker is playing
                self.assertFalse(sense.observe()["ok"])
            t[0] += 2.0
            self.assertFalse(sense.observe()["ok"])                    # still the echo of her words
            t[0] += 4.0
            self.assertTrue(sense.observe()["ok"])                     # the room again
        finally:
            broker.close()

    def test_sound_sense_mic_level_bands(self):
        replies = {"CALL MIC_LEVEL": "OK rms=80 peak=140"}
        broker = FakeUnixBroker(self.sock_path, replies)
        try:
            cli = readers.NrpBrokerClient(str(self.sock_path))
            sense = readers.IrisSoundSense(cli)
            sf = str(self.state_dir / "iris_sound.json")

            res1, rc1 = sense.run(state_file=sf, now=2000.0)
            self.assertEqual(rc1, 0)
            self.assertEqual(res1["emitted"], [])

            broker.replies["CALL MIC_LEVEL"] = "OK rms=2200 peak=3100"
            res2, rc2 = sense.run(state_file=sf, now=2020.0)
            self.assertEqual(rc2, 0)
            self.assertEqual(len(res2["emitted"]), 1)
            self.assertIn("iris_sound sound_level_change", res2["emitted"][0])
            self.assertIn("to=loud", res2["emitted"][0])
        finally:
            broker.close()

    def test_link_health_detects_gap_and_outage(self):
        replies = {
            "PING": "OK pong=1",
            "BROKER_STATUS": "OK reconnects=0 dropped=0 oversize=0",
        }
        broker = FakeUnixBroker(self.sock_path, replies)
        try:
            cli = readers.NrpBrokerClient(str(self.sock_path))
            sense = readers.IrisLinkHealthSense(cli)
            sf = str(self.state_dir / "iris_link.json")

            res1, _ = sense.run(state_file=sf, now=3000.0)
            self.assertEqual(res1["emitted"], [])

            broker.replies["BROKER_STATUS"] = "OK reconnects=1 dropped=3 oversize=1"
            res2, _ = sense.run(state_file=sf, now=3020.0)
            self.assertTrue(any("broker_gap" in line for line in res2["emitted"]))
        finally:
            broker.close()

        # After broker stops, next poll emits esp_link_down without raising.
        res3, rc3 = sense.run(state_file=sf, now=3040.0)
        self.assertEqual(rc3, 0)
        self.assertTrue(any("esp_link_down" in line for line in res3["emitted"]))

    def test_subscribe_and_parse_nrp_events(self):
        events = [
            "BROKER/1 READY",
            "BROKER/1 LINK_UP host=192.168.77.1:4242",
            "NRP/1 0 EVENT MOTION id=iris-00000000000000000000000000000001 ts=1700000001 level=72",
            "NRP/1 0 EVENT CAMERA_CAPTURED artifact=cam_0007.jpg ts=1700000002",
            "BROKER/1 LINK_DOWN reason=usb_replug",
        ]
        broker = FakeUnixBroker(self.sock_path, {}, events=events)
        received: list[str] = []
        try:
            cli = readers.NrpBrokerClient(str(self.sock_path))
            cli.subscribe(received.append, read_timeout=0.5)
        finally:
            broker.close()

        self.assertEqual(len(received), 5)
        parsed = [readers.parse_nrp_event_line(line, receive_ts=1700000010.0) for line in received]
        self.assertIsNone(parsed[0])  # BROKER/1 READY handshake ignored
        self.assertEqual(parsed[1].event, "link_up")
        self.assertEqual(parsed[1].fields["source"], "iris_broker")
        self.assertEqual(parsed[2].event, "motion")
        self.assertEqual(parsed[2].fields["id"], "iris-00000000000000000000000000000001")
        self.assertEqual(parsed[2].fields["capture_ts"], 1700000001)
        self.assertEqual(parsed[2].fields["source"], "iris_esp")
        self.assertEqual(parsed[3].event, "camera_captured")
        self.assertEqual(parsed[3].fields["artifact"], "cam_0007.jpg")
        self.assertEqual(parsed[4].event, "link_down")
        self.assertEqual(parsed[4].fields["source"], "iris_broker")
        self.assertEqual(parsed[4].priority, 40)

    def test_scheduler_steps_all_iris_senses(self):
        replies = {
            "CALL LIGHT_READ": "OK raw=1500",
            "CALL DHT_READ": "OK temp_c=21.0 humidity=50",
            "CALL DISTANCE_READ": "OK cm=100.0",
            "CALL MIC_LEVEL": "OK rms=200",
            "PING": "OK pong=1 reconnects=0 dropped=0",
        }
        broker = FakeUnixBroker(self.sock_path, replies)
        try:
            cli = readers.NrpBrokerClient(str(self.sock_path))
            sched = readers.build_iris_scheduler(cli, state_dir=self.state_dir)
            out = sched.step(now=5000.0)
            self.assertEqual(set(out.keys()), {"iris_env", "iris_sound", "iris_link"})
            for name, (payload, rc) in out.items():
                self.assertEqual(rc, 0, f"{name} failed: {payload}")
                self.assertTrue(payload["ok"])
            self.assertTrue(broker.seen_commands)
            self.assertTrue(all(cmd.startswith("NRP/1 ") for cmd in broker.seen_commands))
        finally:
            broker.close()

    def test_parse_kv_and_080_events_preserve_rest_of_line_text(self):
        kv = readers.parse_kv("priority=5 duty=1 text=something moved by the window")
        self.assertEqual(kv["priority"], 5)
        self.assertEqual(kv["duty"], 1)
        self.assertEqual(kv["text"], "something moved by the window")

        ev_notify = readers.parse_nrp_event_line(
            "NRP/1 0 EVENT NOTIFY priority=5 duty=1 text=something moved by the window",
            receive_ts=1700000020.0,
        )
        self.assertIsNotNone(ev_notify)
        self.assertEqual(ev_notify.event, "notify")
        self.assertEqual(ev_notify.fields["priority"], 5)
        self.assertEqual(ev_notify.fields["duty"], 1)
        self.assertEqual(ev_notify.text, "something moved by the window")

        ev_phrase = readers.parse_nrp_event_line(
            "NRP/1 0 EVENT PHRASE slot=3 text=hello from iris with spaces",
            receive_ts=1700000021.0,
        )
        self.assertIsNotNone(ev_phrase)
        self.assertEqual(ev_phrase.event, "phrase")
        self.assertEqual(ev_phrase.fields["slot"], 3)
        self.assertEqual(ev_phrase.text, "hello from iris with spaces")


if __name__ == "__main__":
    unittest.main()
