#!/usr/bin/env python3
"""Unit tests for common/autonomy/tools/body_doctor.py."""

from pathlib import Path
import tempfile
import unittest

import body_doctor


class BodyDoctorTest(unittest.TestCase):
    def test_parse_kv_and_amixer(self):
        kv = body_doctor.parse_kv_file("capacity_percent=75\ngauge_current_ma_signed=338\n")
        self.assertEqual(kv["capacity_percent"], "75")
        self.assertEqual(kv["gauge_current_ma_signed"], "338")

        am = "numid=12,iface=MIXER,name='Speaker_L_Mute_Switch'\n  : values=off\n"
        self.assertEqual(body_doctor.parse_amixer_switch(am), "off")

    def test_parse_rc_status(self):
        sample = (
            "Runlevel: default\n"
            " lynx-display [ started ]\n"
            " lynx-spectrum [ crashed ]\n"
            " lynx-audio [ starting ]\n"
            " lynx-bluetooth [ failed ]\n"
            " lynx-rtc [ stopped ]\n"
        )
        res = body_doctor.parse_rc_status(sample)
        self.assertEqual(res["crashed"], ["lynx-spectrum"])
        self.assertEqual(res["starting"], ["lynx-audio"])
        self.assertEqual(res["failed"], ["lynx-bluetooth"])
        self.assertEqual(res["stopped_count"], 1)

    def test_power_reads_custom_battery_file(self):
        with tempfile.TemporaryDirectory() as td:
            bf = Path(td) / "battery-last"
            bf.write_text("capacity_percent=80\npack_voltage_mv=8200\ngauge_current_ma_signed=-120\n")
            res = body_doctor.action_power(battery_file=str(bf))
            self.assertTrue(res["ok"])
            self.assertEqual(res["battery"]["capacity_percent"], 80)
            self.assertEqual(res["battery"]["gauge_current_ma_signed"], -120)

    def test_unknown_action_returns_error(self):
        self.assertFalse(body_doctor.dispatch({"action": "nope"})["ok"])


if __name__ == "__main__":
    unittest.main()
