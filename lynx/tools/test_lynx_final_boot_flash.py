"""Offline tests for lynx_final_boot_flash (a fake phone; nothing is sent over USB)."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lynx_final_boot_flash as fb  # noqa: E402

OK = "Sending 'boot_a' (65536 KB)   OKAY [  1.499s]\nWriting 'boot_a'    OKAY [  0.266s]\nFinished.\n"


class Phone:
    """Answers like the proven V53 receipts and records every command."""
    def __init__(self, devices=fb.SERIAL + "\tfastboot\n", flash=(0, OK), **over):
        self.vars = {**fb.EXPECT, "slot-successful:a": "yes", "slot-unbootable:a": "no", "slot-retry-count:a": "7", **over}
        self.devices, self.flash, self.sent = devices, flash, []

    def __call__(self, argv, **kw):
        assert argv[:3] == ["sudo", "-n", str(fb.FASTBOOT)], argv
        if argv[3:] == ["devices"]:
            return subprocess.CompletedProcess(argv, 0, self.devices)
        assert argv[3:5] == ["-s", fb.SERIAL], argv
        cmd = argv[5:]
        self.sent.append(cmd)
        if cmd[0] == "getvar":
            return subprocess.CompletedProcess(argv, 0, f"{cmd[1]}: {self.vars[cmd[1]]}\nFinished. Total time: 0.001s\n")
        if cmd[0] == "flash":
            assert kw["timeout"] is None
            return subprocess.CompletedProcess(argv, *self.flash)
        return subprocess.CompletedProcess(argv, 0, "Rebooting OKAY\n")

    def writes(self):
        return [c for c in self.sent if c[0] != "getvar"]


class FinalFlashTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.blocked = fb.FLASH_BLOCKED
        for name, value in (("LOGS", Path(tmp.name)), ("FLASH_BLOCKED", "")):
            p = mock.patch.object(fb, name, value)
            p.start()
            self.addCleanup(p.stop)

    def run_tool(self, phone, *argv):
        buf = io.StringIO()
        with mock.patch.object(fb.subprocess, "run", phone), contextlib.redirect_stdout(buf):
            code = fb.main(list(argv))
        return code, json.loads(buf.getvalue())

    def flash(self, phone):
        return self.run_tool(phone, "flash", "--confirm", fb.CONFIRM["flash"])

    def rollback(self, phone):
        return self.run_tool(phone, "rollback", "--confirm", fb.CONFIRM["rollback"])

    def test_real_images_and_fastboot_match_the_pins(self):
        phone = Phone()
        self.assertEqual(self.run_tool(phone, "check")[0], 0)
        self.assertEqual(phone.sent, [])

    def test_flash_writes_only_boot_a_once_and_never_reboots(self):
        phone = Phone()
        code, out = self.flash(phone)
        self.assertEqual((code, out["state"]), (0, "written-no-reboot"))
        self.assertEqual(phone.writes(), [["flash", "boot_a", str(fb.IMAGES["flash"][0])]])
        again = Phone()
        self.assertIn("already recorded", self.flash(again)[1]["STOP"])
        self.assertEqual(again.sent, [])
        self.assertEqual(self.rollback(again)[0], 0)   # the way back stays open
        self.assertEqual(again.writes(), [["flash", "boot_a", str(fb.IMAGES["rollback"][0])]])

    def test_the_v55v_attempts_allow_one_v55w_flash_and_no_more(self):
        for name in fb.EARLIER_ATTEMPTS:
            self.assertTrue((fb.NOOBIA / "lynx/logs" / name / "result.json").exists())   # the real receipts
            (fb.LOGS / name).mkdir(parents=True)
        second = Phone()
        self.assertEqual(self.flash(second)[1]["state"], "written-no-reboot")
        third = Phone()
        self.assertIn("already recorded", self.flash(third)[1]["STOP"])
        self.assertEqual(third.sent, [])
        self.assertEqual(self.rollback(third)[0], 0)

    def test_blocked_image_is_never_flashed_but_rollback_stays_open(self):
        with mock.patch.object(fb, "FLASH_BLOCKED", self.blocked or "blocked"):
            phone = Phone()
            self.assertIn("STOP", self.flash(phone)[1])
            self.assertEqual(phone.sent, [])
            self.assertEqual(self.rollback(phone)[0], 0)

    def test_no_confirm_no_contact(self):
        for cmd in ("flash", "rollback", "reboot"):
            phone = Phone()
            self.assertEqual(self.run_tool(phone, cmd)[0], 1)
            self.assertEqual(phone.sent, [])

    def test_any_identity_mismatch_stops_before_the_write(self):
        bad = [Phone(**{k: "wrong"}) for k in fb.EXPECT]
        bad += [Phone(devices=""), Phone(devices="OTHER\tfastboot\n"), Phone(devices=f"{fb.SERIAL}\tfastboot\nOTHER\tfastboot\n")]
        for phone in bad:
            self.assertIn("STOP", self.flash(phone)[1])
            self.assertEqual(phone.writes(), [])

    def test_wrong_image_bytes_stop_both_ways(self):
        with mock.patch.dict(fb.IMAGES, {"rollback": (fb.IMAGES["flash"][0], fb.IMAGES["rollback"][1])}):
            phone = Phone()
            self.assertIn("STOP", self.flash(phone)[1])   # no flash without a ready way back
            self.assertEqual(phone.sent, [])

    def test_rollback_needs_neither_v55r_nor_a_writable_log(self):
        with mock.patch.dict(fb.IMAGES, {"flash": (Path("/nonexistent/v55r.img"), fb.IMAGES["flash"][1])}):
            self.assertIn("STOP", self.flash(Phone())[1])
            phone = Phone()
            self.assertEqual(self.rollback(phone)[0], 0)
            self.assertEqual(phone.writes(), [["flash", "boot_a", str(fb.IMAGES["rollback"][0])]])
        with mock.patch.object(fb, "receipt", side_effect=OSError("disk full")):
            phone = Phone()
            self.assertIn("not flashing", self.flash(phone)[1]["STOP"])
            self.assertEqual(phone.writes(), [])
            code, out = self.rollback(phone)
            self.assertEqual(code, 0)
            self.assertIn("disk full", out["receipt_error"])

    def test_corrupt_v53_stops_rollback(self):
        with mock.patch.dict(fb.IMAGES, {"rollback": (fb.IMAGES["flash"][0], fb.IMAGES["rollback"][1])}):
            phone = Phone()
            self.assertIn("STOP", self.rollback(phone)[1])
            self.assertEqual(phone.sent, [])

    def test_overlapping_writes_are_refused(self):
        with fb.only_one():
            phone = Phone()
            self.assertIn("still running", self.flash(phone)[1]["STOP"])
            self.assertEqual(phone.sent, [])
        self.assertEqual(self.flash(Phone())[0], 0)   # released

    def test_usb_and_sudo_errors_are_shown(self):
        def denied(argv, **kw):
            return subprocess.CompletedProcess(argv, 1, "sudo: a password is required\n")
        self.assertIn("a password is required", self.run_tool(denied, "identity")[1]["STOP"])
        missing = mock.Mock(side_effect=FileNotFoundError("sudo"))
        self.assertIn("could not start", self.run_tool(missing, "identity")[1]["STOP"])

    def test_failed_write_blocks_reboot_until_rollback_succeeds(self):
        phone = Phone(flash=(1, "Sending OKAY\nWriting FAILED (remote: x)\n"))
        code, out = self.flash(phone)
        self.assertEqual((code, out["state"]), (1, "WRITE-FAILED"))
        self.assertIn("rollback", out["next"])
        self.assertIn("STOP", self.run_tool(Phone(), "reboot", "--confirm", "REBOOT")[1])
        self.assertEqual(self.rollback(Phone())[0], 0)
        self.assertEqual(self.run_tool(Phone(), "reboot", "--confirm", "REBOOT")[0], 0)

    def test_rollback_on_slot_b_writes_but_warns(self):
        code, out = self.rollback(Phone(**{"current-slot": "b"}))
        self.assertEqual(code, 0)
        self.assertIn("do NOT reboot", out["warning"])


if __name__ == "__main__":
    unittest.main()
