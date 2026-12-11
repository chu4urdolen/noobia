"""Watcher reporter: urgent at once, digest every 30 min, never replays, holds for a Council, keeps on failure."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("NOOBIA", str(ROOT))
from common.autonomy.senses import report  # noqa: E402

NOW = 1797030000.0
MIN = 60


class ReportTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        (self.dir / "boot_id").write_text("fa6b0391-0000\n")
        self.logs = [self.dir / "capture_gap.jsonl", self.dir / "wire.jsonl"]
        for log in self.logs:
            log.write_text(json.dumps({"t": "old", "emitted": ["NOOBIA P1 capture gap.stale | history"]}) + "\n")
        self.presence = self.dir / "presence.json"
        self.config = {"logs": [str(p) for p in self.logs], "logs_dir": str(self.dir), "deliver": ["deliver"],
                       "state": str(self.dir / "state.json"), "log": str(self.dir / "report.jsonl"),
                       "boot_id_file": str(self.dir / "boot_id"), "presence": str(self.presence),
                       "urgent_max": 1, "urgent_gap_s": 600, "digest_s": 1800, "max_pending": 200}
        self.now, self.sent, self.ok = NOW, [], True

    def sense(self, log, *lines, t="2026-12-12T01:00:00Z"):
        with open(self.logs[log], "a") as fh:
            fh.write(json.dumps({"t": t, "emitted": list(lines), "noticed": list(lines) or "nothing"}) + "\n")

    def step(self, dry_run=False):
        def fake(command, message, timeout):
            if self.ok:
                self.sent.append(message)
            return self.ok, "delivered" if self.ok else "Argus chat failed"
        return report.run(self.config, dry_run=dry_run, now_fn=lambda: self.now, deliver_fn=fake,
                          temp_fn=lambda: 45.0)

    def test_first_run_never_replays_history(self):
        self.assertEqual(self.step()["result"], "nothing new")
        self.assertEqual(self.sent, [])

    def test_urgent_goes_at_once_routine_waits_for_digest(self):
        self.step()
        self.sense(1, "NOOBIA P5 wire clock.boot boot=fa6b0391 | at boot my clock was 0.1 s off")
        self.now += 2 * MIN
        self.assertEqual(self.step()["result"], "delivered")    # first digest is due at once (none sent yet)
        self.sense(1, "NOOBIA P5 wire uplink.strong | signal -60 dBm")
        self.now += 2 * MIN
        self.assertEqual(self.step()["result"], "waiting for the digest")
        self.sense(0, "NOOBIA P1 capture notes.behind behind=28 | 28 archived notes not in the record")
        self.now += 2 * MIN
        self.assertEqual(self.step()["result"], "delivered")    # urgent: does not wait for the digest
        self.assertIn("URGENT", self.sent[-1])
        self.assertIn("notes.behind", self.sent[-1])
        self.assertIn("uplink.strong", self.sent[-1])           # the waiting routine one travels along
        self.assertEqual(len(self.sent), 2)

    def test_urgent_wakes_are_spaced(self):
        self.step()
        self.sense(0, "NOOBIA P1 capture jobs.failed failed=1 | 1 jobs failed")
        self.now += MIN
        self.step()
        self.sense(0, "NOOBIA P1 capture gap.stale | ledger")
        self.now += MIN
        self.assertEqual(self.step()["result"], "waiting for the digest")   # within urgent_gap_s
        self.now += 10 * MIN
        self.assertEqual(self.step()["result"], "delivered")
        self.assertEqual(len(self.sent), 2)

    def test_quiet_senses_never_wake(self):
        self.step()
        self.sense(0)                                            # a run that noticed nothing
        self.now += 60 * MIN
        self.assertEqual(self.step()["result"], "nothing new")
        self.assertEqual(self.sent, [])

    def test_council_holds_then_delivers(self):
        self.step()
        self.presence.write_text(json.dumps({"heartbeat": NOW, "council": {"id": 3}}))
        self.sense(0, "NOOBIA P1 capture gap.stale | forge_export")
        self.now += MIN
        self.assertEqual(self.step()["result"], "holding: a Council is open")
        self.presence.write_text(json.dumps({"heartbeat": self.now, "council": None}))
        self.now += MIN
        self.assertEqual(self.step()["result"], "delivered")

    def test_failed_delivery_keeps_notices(self):
        self.step()
        self.sense(0, "NOOBIA P1 capture gap.stale | forge_export")
        self.ok = False
        self.now += MIN
        self.assertEqual(self.step()["result"], "delivery failed")
        self.ok = True
        self.now += 11 * MIN
        self.assertEqual(self.step()["result"], "delivered")
        self.assertIn("gap.stale", self.sent[-1])

    def test_message_is_bounded(self):
        self.step()
        for n in range(100):
            self.sense(1, f"NOOBIA P5 wire uplink.errors new={n} | " + "x" * 200)
        self.now += 31 * MIN
        rec = self.step(dry_run=True)
        self.assertLessEqual(rec["message_chars"], report.MAX_MESSAGE)
        self.assertIn("more in the logs", rec["message"])

    def test_payload_fits_the_chat_tool(self):
        data = report.payload("é" * 3800 + '"' * 200)
        self.assertLessEqual(len(data), report.MAX_PAYLOAD)
        self.assertIn("message", json.loads(data))

    def test_real_delivery_command(self):
        ok, detail = report.deliver([sys.executable, "-c", "import sys,json; m=json.load(sys.stdin)['message']; sys.exit(0 if m=='hi' else 3)"], "hi", 10)
        self.assertTrue(ok, detail)
        ok, detail = report.deliver([sys.executable, "-c", "import sys; print('chat busy', file=sys.stderr); sys.exit(1)"], "hi", 10)
        self.assertEqual((ok, detail), (False, "chat busy"))

    def test_rotated_log_is_read_from_the_start(self):
        self.step()
        self.logs[1].unlink()
        self.sense(1, "NOOBIA P1 wire uplink.down iface=wlan0 | wlan0 is down")
        self.now += MIN
        self.assertEqual(self.step()["result"], "delivered")

    def test_every_run_is_logged(self):
        self.step(); self.step()
        rows = [json.loads(l) for l in Path(self.config["log"]).read_text().splitlines()]
        self.assertEqual([r["result"] for r in rows], ["nothing new", "nothing new"])

    def test_argus_config_is_valid(self):
        config = json.loads((ROOT / "argus/watcher/report.json").read_text())
        self.assertEqual(config["deliver"][-1], "/noobia/argus/tools/argus_web_chat.py")
        self.assertEqual((config["urgent_max"], config["digest_s"]), (1, 1800))


if __name__ == "__main__":
    unittest.main()
