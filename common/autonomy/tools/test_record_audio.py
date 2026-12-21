"""record_audio.py with a pretend recorder: temporary clips are pruned, kept ones only leave by her hand."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).with_name("record_audio.py")


class RecordAudio(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        recorder = self.root / "recorder.py"
        self.log, self.screen = self.root / "log", self.root / "screen"
        self.screen.mkdir()
        recorder.write_text("import sys\nfrom pathlib import Path\n"
                            f"meta = Path({str(self.screen)!r}, 'sketchbook_popup.meta')\n"
                            f"open({str(self.log)!r}, 'a').write('mic, screen says ' + meta.read_text().split(chr(10))[1] + chr(10))\n"
                            "sys.stdout.buffer.write(b'\\1\\0' * 48000 * int(sys.argv[1]))\n")
        self.chime = self.root / "media"
        self.chime.write_text(f"#!/bin/sh\necho \"$*\" >> {self.log}\n")
        self.chime.chmod(0o755)
        self.env = {**os.environ, "LYNX_MEDIA_BIN": str(self.chime), "NOOBIA_HEADS_UP_READ_S": "0",
                    "NOOBIA_SKETCHBOOK_DISPLAY_DIR": str(self.screen), "LYNX_MIC_CLIP_BIN": str(recorder), "NOOBIA_CLIP_DIR": str(self.root / "tmp"),
                    "NOOBIA_KEPT_CLIP_DIR": str(self.root / "kept")}

    def call(self, **req):
        run = subprocess.run([sys.executable, str(TOOL)], input=json.dumps(req), env=self.env,
                             capture_output=True, text=True, timeout=30)
        answer = json.loads(run.stdout)
        self.assertEqual(run.returncode, 0 if answer["ok"] else 1)
        return answer

    def test_kept_clips_survive_and_temporary_ones_do_not(self):
        kept = [self.call(action="record", seconds=1, keep=True)["audio_path"] for _ in range(7)]
        for _ in range(7):
            self.assertFalse(self.call(action="record", seconds=1)["kept"])
        clips = self.call(action="list")["clips"]
        self.assertEqual(sorted(c["audio_path"] for c in clips if c["kept"]), sorted(kept))
        self.assertEqual(sum(not c["kept"] for c in clips), 5)
        self.assertEqual({c["duration_s"] for c in clips}, {1.0})
        self.assertEqual(oct(Path(kept[0]).stat().st_mode & 0o777), "0o600")
        self.assertEqual(oct((self.root / "kept").stat().st_mode & 0o777), "0o700")

    def test_every_recording_is_announced_first(self):
        answer = self.call(action="record", seconds=2, keep=True)
        self.assertIn("chime", answer["heads_up"])
        self.assertEqual(self.log.read_text().splitlines(), ["play sound chime", "mic, screen says Microphone"])
        self.assertTrue((self.screen / "sketchbook_popup.meta").read_text().startswith("0\n"))      # off again afterwards

    def test_without_a_sign_the_microphone_stays_closed(self):
        self.chime.write_text("#!/bin/sh\necho no speaker >&2\nexit 1\n")
        for action in ("record", "record_and_analyse"):
            answer = self.call(action=action, seconds=1)
            self.assertIn("microphone stayed closed", answer["error"])
            self.assertIn("no speaker", answer["error"])
        self.chime.write_text("#!/bin/sh\n")
        self.env["NOOBIA_SKETCHBOOK_DISPLAY_DIR"] = str(self.root / "nowhere")
        self.assertIn("no words on the screen", self.call(action="record", seconds=1)["error"])
        self.assertFalse(self.log.exists())                       # the recorder never ran
        self.assertEqual(self.call(action="list")["clips"], [])

    def test_a_temporary_clip_can_be_kept_and_a_kept_one_deleted(self):
        path = self.call(action="record", seconds=1)["audio_path"]
        moved = self.call(action="keep", audio_path=path)["audio_path"]
        self.assertFalse(Path(path).exists())
        self.assertTrue(Path(moved).is_file())
        self.assertTrue(self.call(action="delete", audio_path=moved)["deleted"])
        self.assertEqual(self.call(action="list")["clips"], [])

    def test_only_her_own_clips_can_be_deleted(self):
        outside = self.root / "clip_x.wav"
        outside.write_text("x")
        (self.root / "kept").mkdir()
        for path in (str(outside), str(self.root / "kept/../clip_x.wav"), "", "/etc/passwd"):
            self.assertIn("not one of your clips", self.call(action="delete", audio_path=path)["error"])
        self.assertTrue(outside.exists())

    def test_the_recorders_own_limit_is_said_plainly(self):
        self.assertIn("1 to 10 seconds", self.call(action="record", seconds=12)["error"])
        self.assertIn("Unknown action", self.call(action="listen")["error"])


if __name__ == "__main__":
    unittest.main()
