#!/usr/bin/env python3
"""Unit tests for lynx_inspiration_service.py."""

from __future__ import annotations

import unittest

from lynx.senses.inspiration import lynx_inspiration_service as insp


class _FixedRng:
    def __init__(self, seq):
        self.seq = list(seq)

    def randint(self, a, b):
        return self.seq.pop(0)


class InspirationRollerTest(unittest.TestCase):
    def test_fires_only_on_one_and_respects_cooldown(self):
        r = insp.InspirationRoller(odds=10000, cooldown_s=300.0, rng=_FixedRng([42, 1, 1, 1]))
        self.assertEqual(r.step(1000.0), (False, 42))
        self.assertEqual(r.step(1001.0), (True, 1))
        # Within cooldown
        self.assertEqual(r.step(1100.0), (False, 1))
        # After cooldown
        self.assertEqual(r.step(1302.0), (True, 1))
        self.assertEqual(r.sparks, 2)

    def test_power_saving_skips_roll(self):
        r = insp.InspirationRoller(odds=1, cooldown_s=0.0, rng=_FixedRng([1]))
        self.assertEqual(r.step(1000.0, power_saving=True), (False, 0))
        self.assertEqual(r.rolls, 0)


if __name__ == "__main__":
    unittest.main()
