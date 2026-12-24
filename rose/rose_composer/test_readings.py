import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "common/nexus_web")]
import nexus_web  # noqa: E402
import readings  # noqa: E402

BEATS = [round(0.5 * i, 3) for i in range(1, 80)]


class Readings(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        run = Path(self.dir.name) / "a-song-123456-6"
        run.mkdir()
        facts = {"decode": {"duration_s": 40.0}, "tempo": {"mix": {"bpm": 120.0, "trust": "high"}}, "sequences": {"metre": {"heard": True, "beats_per_bar": 4, "share": 1.0}}}
        (run / "status.json").write_text(json.dumps({"run": run.name, "state": "done", "facts": facts}))
        (run / "beats.json").write_text(json.dumps({"mix": {"beats_s": BEATS, "downbeats_s": BEATS[::4]}}))
        (run / "notes.json").write_text(json.dumps({"piano": [{"start_s": 1, "end_s": 2, "pitch": 60, "velocity": 90}], "drums": []}))
        (run / "loudness.csv").write_text("centre_s,mix\n0.2,-20\n0.3,\n0.4,-21\n")
        self.run_ = run
        patch = mock.patch.object(readings, "RUNS", Path(self.dir.name))
        patch.start()
        self.addCleanup(patch.stop)

    def test_both_readings_stay_and_the_taps_as_they_came(self):
        machine = (self.run_ / "beats.json").read_bytes()
        got = readings.add(self.run_.name, {"name": "Tom", "tapped_s": [t + 0.06 for t in BEATS[:33]], "late_ms": 60, "first_of_bar": [0, 4], "comment": "ah"})
        self.assertEqual((got["tapped_s"][0], got["beats_s"][0], got["downbeats_s"]), (0.56, 0.5, [0.5, 2.5]))
        self.assertTrue(all(p["shared"] == 1.0 and p["bpm"] == 120.0 == p["other_bpm"] for p in got["beside_the_machine"]))
        readings.add(self.run_.name, {"name": "Tom", "tapped_s": BEATS[::2]})
        kept = readings.readings(self.run_.name)
        self.assertEqual([len(r["beats_s"]) for r in kept], [33, 40])
        self.assertEqual((self.run_ / "beats.json").read_bytes(), machine)

    def test_a_disagreement_is_shown_where_it_is(self):
        other = BEATS[:40] + [b + 0.25 for b in BEATS[40:]]
        shared = [p["shared"] for p in readings.compare(BEATS, other)]
        self.assertEqual(shared[:5] + shared[-4:], [1.0] * 5 + [0.0] * 4)

    def test_it_can_say_that_it_is_uncertain(self):
        self.assertEqual(readings.uncertain(BEATS, 40), [])
        lost = BEATS[:30]
        for gap in (0.9, 0.3, 1.4, 0.4, 2.0, 0.5, 1.1, 0.3) * 2:
            lost.append(round(lost[-1] + gap, 3))
        steady = lost + [round(lost[-1] + 0.5 * i, 3) for i in range(1, 30)]
        where = readings.uncertain(steady, 60)
        self.assertEqual(len(where), 1)
        self.assertTrue(12 < where[0]["from_s"] < 16 and lost[-1] - 2 < where[0]["to_s"] < lost[-1] + 3, where)
        slowly = [0.0]
        while len(slowly) < 80:
            slowly.append(slowly[-1] + 0.5 + 0.006 * len(slowly))        # slowing down evenly is not being lost
        self.assertEqual(readings.uncertain(slowly, 90), [])

    def test_through_the_web(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), nexus_web.make_handler(None))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}/api/v1/composer"

        def ask(path, body=None, kind="application/json"):
            try:
                with urllib.request.urlopen(urllib.request.Request(base + path, data=body, headers={"Content-Type": kind} if body else {}), timeout=5) as r:
                    return r.status, json.load(r)
            except urllib.error.HTTPError as exc:
                with exc:
                    return exc.code, json.load(exc)
        self.assertEqual([r["run"] for r in ask("")[1]["runs"]], [self.run_.name])
        self.assertEqual(ask("/" + self.run_.name)[1]["machine"]["uncertain"], [])
        good = {"name": "Rose", "tapped_s": [1, 2, 3]}
        self.assertEqual(ask(f"/{self.run_.name}/readings", json.dumps(good).encode())[0], 201)
        self.assertEqual(ask(f"/{self.run_.name}/readings", json.dumps(good).encode(), "text/plain")[0], 400)
        for bad in (good | {"name": " "}, good | {"tapped_s": [1]}, good | {"tapped_s": [1, 99]}, good | {"tapped_s": [1, None]}, good | {"tapped_s": [1, float("nan")]},
                    good | {"first_of_bar": [7]}, good | {"late_ms": 9999}, [], {}):
            self.assertEqual(ask(f"/{self.run_.name}/readings", json.dumps(bad).encode())[0], 400, bad)
        self.assertEqual(ask("/no-song")[0], 404)
        self.assertEqual(len(os.listdir(self.run_ / "readings")), 1)

    def test_notes_as_played_and_straightened_are_two_sounds_on_one_clock(self):
        (self.run_ / "midi").mkdir()
        head = b"MThd" + (6).to_bytes(4, "big") + bytes([0, 0, 0, 1, 1, 224])                 # 480 ticks a beat, 120 beats a minute
        for name, wait in (("all", 0x87_00), ("all-quantised", 0x87_40)):                      # the note starts at 896 or 960 ticks
            track = wait.to_bytes(2, "big") + bytes([0x90, 69, 100, 0x83, 0x60, 0x80, 69, 0, 0, 0xFF, 0x2F, 0])
            (self.run_ / "midi" / f"{name}.mid").write_bytes(head + b"MTrk" + len(track).to_bytes(4, "big") + track)
        starts = []
        for version in ("played", "straight"):
            sound = readings.audio(self.run_.name, version)
            raw = readings.subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-f", "s16le", "-ac", "1", "-ar", "8000", "-"], input=sound, capture_output=True).stdout
            loud = [abs(int.from_bytes(raw[i:i + 2], "little", signed=True)) for i in range(0, len(raw), 2)]
            starts.append(next(i for i, v in enumerate(loud) if v > 1500) / 8000)
        self.assertAlmostEqual(starts[0], 0.933, delta=0.03)
        self.assertAlmostEqual(starts[1], 1.0, delta=0.03)
        self.assertEqual([p.name for p in self.run_.iterdir() if p.is_dir()], ["midi"])
        with self.assertRaises(LookupError):
            (self.run_ / "midi/all.mid").unlink()
            readings.audio(self.run_.name, "played")


if __name__ == "__main__":
    unittest.main()
