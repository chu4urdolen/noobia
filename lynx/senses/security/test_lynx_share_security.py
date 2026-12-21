"""LNX-91: Lynx's own terms and switch, with the common share_lines.py and a pretend outbox."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lynx_share_security as share  # noqa: E402


class Talk:
    def __init__(self):
        self.sent = []

    def say(self, to, message):
        self.sent.append((to, message))
        return {"ok": True, "id": "m1"}

    def status(self, _):
        return {"ok": True, "status": "delivered"}


class Share(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.talk = Path(tmp.name), Talk()
        module, _ = share.share_lines()
        config = json.loads((share.HERE / "share-with-argus.json").read_text())
        config.update(log=str(self.dir / "security.jsonl"), state=str(self.dir / "state/state.json"))
        (self.dir / "share-with-argus.json").write_text(json.dumps(config))
        for patch in (mock.patch.dict(share._loaded, {"module": module, "talk": self.talk}),
                      mock.patch.object(share, "HERE", self.dir), mock.patch.object(share, "OFF", self.dir / "off")):
            patch.start()
            self.addCleanup(patch.stop)

    def write(self, *events):
        with (self.dir / "security.jsonl").open("a") as fh:
            fh.writelines(json.dumps({"event": e, "text": "x"}) + "\n" for e in events)

    def test_her_history_goes_with_the_first_urgent_line_and_only_once(self):
        self.write("config.changed", "anomaly", "probe.detected")
        self.assertEqual(share.run()[0]["result"], "sent")
        self.assertEqual(self.talk.sent[0][0], "Argus")
        self.assertIn("3 lines", self.talk.sent[0][1])
        self.assertEqual(share.run()[0]["result"], "nothing new")
        self.write("security.authentication.failed")                       # not on the agreed urgent list
        self.assertEqual(share.run()[0]["result"], "waiting for the digest")
        self.assertEqual(len(self.talk.sent), 1)

    def test_her_switch_stops_everything(self):
        self.write("probe.detected")
        (self.dir / "off").touch()
        self.assertEqual(share.run(), ({"ok": True, "sense": "share", "result": "off, by Lynx's switch"}, 0))
        self.assertEqual(self.talk.sent, [])


if __name__ == "__main__":
    unittest.main()
