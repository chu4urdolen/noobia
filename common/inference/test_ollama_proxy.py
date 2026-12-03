#!/usr/bin/env python3
"""Unit tests for the Noobia priority GPU queue in ollama-proxy.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import threading
import time
import unittest


def _load_proxy():
    path = Path(__file__).resolve().parent / "ollama-proxy.py"
    spec = importlib.util.spec_from_file_location("ollama_proxy", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


proxy = _load_proxy()


class GpuArbiterTest(unittest.TestCase):
    def test_high_priority_acquires_immediately_when_free(self):
        arb = proxy.GpuArbiter(low_idle_wait_s=0.3)
        t0 = time.monotonic()
        with arb.acquire("high"):
            st = arb.status()
            self.assertTrue(st["busy"])
            self.assertEqual(st["holder"], "high")
        dt = time.monotonic() - t0
        self.assertLess(dt, 0.1)
        self.assertFalse(arb.status()["busy"])

    def test_low_priority_waits_for_idle_window_after_busy(self):
        arb = proxy.GpuArbiter(low_idle_wait_s=0.18)
        with arb.acquire("high"):
            pass  # sets _last_free_at = now
        t0 = time.monotonic()
        with arb.acquire("low"):
            waited = time.monotonic() - t0
            self.assertEqual(arb.status()["holder"], "low")
        self.assertGreaterEqual(waited, 0.15)

    def test_high_priority_preempts_waiting_low_priority(self):
        arb = proxy.GpuArbiter(low_idle_wait_s=0.2)
        order: list[str] = []
        low_started = threading.Event()
        high1_holding = threading.Event()
        release_high1 = threading.Event()

        def high1():
            with arb.acquire("high"):
                order.append("high1")
                high1_holding.set()
                release_high1.wait(timeout=2.0)

        def low():
            high1_holding.wait(timeout=2.0)
            low_started.set()
            with arb.acquire("low"):
                order.append("low")

        def high2():
            low_started.wait(timeout=2.0)
            time.sleep(0.05)  # let low enter the wait queue first
            with arb.acquire("high"):
                order.append("high2")

        t1 = threading.Thread(target=high1)
        tl = threading.Thread(target=low)
        t2 = threading.Thread(target=high2)
        t1.start()
        tl.start()
        t2.start()
        high1_holding.wait(timeout=2.0)
        time.sleep(0.1)
        release_high1.set()
        t1.join(timeout=3.0)
        t2.join(timeout=3.0)
        tl.join(timeout=3.0)
        self.assertEqual(order, ["high1", "high2", "low"])

    def test_high_arriving_during_low_idle_grace_goes_first(self):
        arb = proxy.GpuArbiter(low_idle_wait_s=0.25)
        order: list[str] = []

        # Trigger a brief high turn so _last_free_at is now
        with arb.acquire("high"):
            order.append("high1")

        def low():
            with arb.acquire("low"):
                order.append("low")

        tl = threading.Thread(target=low)
        tl.start()
        time.sleep(0.05)  # low is in its 0.25s idle grace wait
        with arb.acquire("high"):
            order.append("high2")
        tl.join(timeout=3.0)
        self.assertEqual(order, ["high1", "high2", "low"])


if __name__ == "__main__":
    unittest.main()
