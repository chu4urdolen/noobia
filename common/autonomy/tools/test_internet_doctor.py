#!/usr/bin/env python3
"""Unit tests for common/autonomy/tools/internet_doctor.py."""

import unittest

import internet_doctor


class InternetDoctorTest(unittest.TestCase):
    def test_parse_rdap_summary(self):
        sample = {
            "handle": "1.1.1.0 - 1.1.1.255",
            "name": "APNIC-LABS",
            "country": "AU",
            "startAddress": "1.1.1.0",
            "endAddress": "1.1.1.255",
            "ipVersion": "v4",
            "status": ["active"],
            "entities": [
                {"roles": ["registrant"], "vcardArray": ["vcard", [["fn", {}, "text", "APNIC Research"]]]}
            ],
        }
        s = internet_doctor.parse_rdap_summary(sample)
        self.assertEqual(s["name"], "APNIC-LABS")
        self.assertEqual(s["country"], "AU")
        self.assertEqual(s["entities"][0]["name"], "APNIC Research")

    def test_parse_dig_and_mtr(self):
        self.assertEqual(internet_doctor.parse_dig_short("93.184.216.34\n;comment\n"), ["93.184.216.34"])
        mtr = "  1.|-- 192.168.100.1  0.0%  3  1.2  1.5  1.1  2.0  0.4\n"
        hops = internet_doctor.parse_mtr_hops(mtr)
        self.assertEqual(hops[0]["hop"], 1)
        self.assertEqual(hops[0]["host"], "192.168.100.1")
        self.assertEqual(hops[0]["avg_ms"], 1.5)

    def test_target_validation_rejects_flags_and_shell(self):
        with self.assertRaises(ValueError):
            internet_doctor._valid_target("-f")
        with self.assertRaises(ValueError):
            internet_doctor._valid_target("1.1.1.1;id")

    def test_unknown_action(self):
        self.assertFalse(internet_doctor.dispatch({"action": "bogus"})["ok"])


if __name__ == "__main__":
    unittest.main()
