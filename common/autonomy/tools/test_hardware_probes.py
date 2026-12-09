#!/usr/bin/env python3
"""Unit tests for common/autonomy/tools/hardware_probes.py."""

from pathlib import Path
import tempfile
import unittest

import hardware_probes


class HardwareProbesTest(unittest.TestCase):
    def test_parse_kpd_interrupts(self):
        txt = (
            " 99: 0 0 0 0 0 0 0 0 GICv3 170 Edge mtk-kpd\n"
            "288: 2 0 0 0 0 0 0 0 mtk-eint 12 Edge mtk-kpd-vol-down\n"
        )
        res = hardware_probes.parse_kpd_interrupts(txt)
        self.assertEqual(res["mtk-kpd"], 0)
        self.assertEqual(res["mtk-kpd-vol-down"], 2)

    def test_buttons_probe_from_fixtures(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            mods = p / "modules"
            mods.write_text("mtk_kpd 16384 0 - Live 0x0\n")
            irqs = p / "interrupts"
            irqs.write_text("288: 4 0 0 0 0 0 0 0 mtk-eint 12 Edge mtk-kpd-vol-down\n")
            devs = p / "devices"
            devs.write_text('I: Bus=0019\nN: Name="mtk-kpd"\nH: Handlers=event2 \n')
            res = hardware_probes.action_buttons(str(mods), str(irqs), str(devs))
            self.assertTrue(res["mtk_kpd_loaded"])
            self.assertFalse(res["mtk_pmic_keys_loaded"])
            self.assertEqual(res["input_handler"], "event2")
            self.assertEqual(res["irq_counts"]["mtk-kpd-vol-down"], 4)

    def test_all_and_unknown_action(self):
        self.assertTrue(hardware_probes.dispatch({"action": "all"})["ok"])
        self.assertFalse(hardware_probes.dispatch({"action": "nope"})["ok"])


if __name__ == "__main__":
    unittest.main()
