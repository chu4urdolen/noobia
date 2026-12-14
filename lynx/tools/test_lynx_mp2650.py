#!/usr/bin/env python3
"""Offline checks for the MP2650 snapshot decoder (never touches Lynx)."""
import unittest

import lynx_mp2650 as mp


def snapshot(**bytes_):
    regs = {r: 0 for r in range(0x16)}
    regs.update({int(k[1:], 16): v for k, v in bytes_.items()})
    lines = [f"byte_{r:02x}={v}" for r, v in regs.items()]
    lines += [f"word_{r:02x}={0x0100 << 6}" for r in range(0x16, 0x29, 2)]
    return "\n".join(lines) + "\n"


class DecodeTest(unittest.TestCase):
    def test_limits_and_status(self):
        # 500 mA input (0x0A), 3 A charge (60), 8.4 V (2S): (8400*10-37125... per cell steps)
        out = mp.decode(mp.parse(snapshot(r00=0x0A, r02=60, r08=0x12, r09=0x4C, r13=0x08, r14=0)))
        self.assertTrue(out["ok"])
        self.assertEqual(out["input_current_limit_mA"], 500)
        self.assertEqual(out["charge_current_mA"], 3000)
        self.assertEqual(out["cells"], 2)
        self.assertTrue(out["charge_enabled"])
        self.assertFalse(out["otg_enabled"])
        self.assertEqual(out["watchdog"], "disabled")
        self.assertEqual(out["status"]["charging"], "fast_charge")
        self.assertTrue(out["status"]["vin_power_good"])
        self.assertEqual(out["faults"]["charge"], "normal")

    def test_adc_words_use_upper_ten_bits(self):
        out = mp.decode(mp.parse(snapshot()))
        self.assertEqual(out["adc"]["battery_mV"], 256 * 12.5)
        self.assertEqual(out["adc"]["input_current_mA"], 256 * 6.25)

    def test_read_error_is_not_ok(self):
        text = snapshot().replace("byte_13=0", "byte_13=-121")
        out = mp.decode(mp.parse(text))
        self.assertFalse(out["ok"])
        self.assertIn("0x13", out["read_errors"])


if __name__ == "__main__":
    unittest.main()
