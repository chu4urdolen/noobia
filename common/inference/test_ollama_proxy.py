#!/usr/bin/env python3
"""Unit tests for the Noobia priority GPU queue in ollama-proxy.py."""

from __future__ import annotations

import errno
import importlib.util
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import MagicMock, call, patch


def _load_proxy():
    path = Path(__file__).resolve().parent / "ollama-proxy.py"
    spec = importlib.util.spec_from_file_location("ollama_proxy", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


proxy = _load_proxy()


class LarkDoorListenerTest(unittest.TestCase):
    def test_missing_tunnel_address_uses_only_optional_thread_and_retries(self):
        loopback, lan, lark = MagicMock(), MagicMock(), MagicMock()
        created = [loopback, lan, OSError(errno.EADDRNOTAVAIL, "address unavailable"), lark]

        lan_thread, lark_thread = MagicMock(), MagicMock()
        lark_thread.start.side_effect = lambda: proxy.serve_lark_door(8080)

        with (patch.object(proxy, "warm_model"),
              patch.object(proxy.sys, "argv", ["proxy", "--lark-door", "--dushich-port", "0"]),
              patch.object(proxy, "ThreadingHTTPServer", side_effect=created) as bind,
              patch.object(proxy.threading, "Thread", side_effect=[lan_thread, lark_thread]) as thread,
              patch.object(proxy.time, "sleep") as sleep,
              patch("builtins.print")):
            proxy.main()

        self.assertEqual(bind.call_args_list, [
            call(("127.0.0.1", 8080), proxy.Handler),
            call(("192.168.100.106", 8080), proxy.Handler),
            call(("10.77.241.3", 8080), proxy.Handler),
            call(("10.77.241.3", 8080), proxy.Handler),
        ])
        self.assertEqual(thread.call_args_list, [
            call(target=lan.serve_forever, daemon=True),
            call(target=proxy.serve_lark_door, args=(8080,), daemon=True),
        ])
        lan_thread.start.assert_called_once_with()
        lark_thread.start.assert_called_once_with()
        sleep.assert_called_once_with(5)
        loopback.serve_forever.assert_called_once_with()
        lark.serve_forever.assert_called_once_with()


class GpuArbiterTest(unittest.TestCase):
    def test_only_contact_book_lynx_ip_gets_first_lane(self):
        with patch.object(proxy, "contact_get", return_value={"ip": "192.0.2.7"}):
            self.assertEqual(proxy.priority_for_client("192.0.2.7"), "lynx")
            self.assertEqual(proxy.priority_for_client("192.0.2.8"), "high")
            self.assertEqual(proxy.priority_for_client("192.0.2.7", "low"), "low")

    def test_lynx_goes_before_argus_when_both_wait(self):
        arb = proxy.GpuArbiter()
        order: list[str] = []

        def wait_for_lane(lane: str):
            with arb.acquire(lane):
                order.append(lane)

        with arb.acquire("low"):
            argus = threading.Thread(target=wait_for_lane, args=("high",))
            lynx = threading.Thread(target=wait_for_lane, args=("lynx",))
            argus.start()
            lynx.start()
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                with arb._cond:
                    if arb._high_waiting and arb._lynx_waiting:
                        break
                time.sleep(0.005)
            else:
                self.fail("both clients did not enter the queue")
        argus.join(timeout=2.0)
        lynx.join(timeout=2.0)
        self.assertEqual(order, ["lynx", "high"])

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

    def test_default_secondary_queue_waits_after_priority_not_after_low(self):
        arb = proxy.GpuArbiter()
        self.assertEqual(arb.low_idle_wait_s, 0.5)

        # Idle arbiter or back-to-back low turns incur zero grace delay.
        t0 = time.monotonic()
        with arb.acquire("low"):
            self.assertEqual(arb.status()["holder"], "low")
        with arb.acquire("low"):
            waited_after_low = time.monotonic() - t0
            self.assertEqual(arb.status()["holder"], "low")
        self.assertLess(waited_after_low, 0.1)

        # After a Lynx turn, low waits the 0.5s quiet grace so multi-round tool turns stay seamless.
        with arb.acquire("lynx"):
            pass
        t1 = time.monotonic()
        with arb.acquire("low"):
            waited_after_lynx = time.monotonic() - t1
            self.assertEqual(arb.status()["holder"], "low")
        self.assertGreaterEqual(waited_after_lynx, 0.45)

    def test_lynx_arriving_during_default_post_lynx_grace_goes_first(self):
        arb = proxy.GpuArbiter()
        order: list[str] = []
        with arb.acquire("lynx"):
            order.append("lynx1")

        def low():
            with arb.acquire("low"):
                order.append("low")

        tl = threading.Thread(target=low)
        tl.start()
        time.sleep(0.1)  # low is inside the 0.5s post-Lynx quiet grace
        with arb.acquire("lynx"):
            order.append("lynx2")
        tl.join(timeout=3.0)
        self.assertEqual(order, ["lynx1", "lynx2", "low"])

    def test_ticket_preempts_secondary_and_redeems_without_waiting(self):
        arb = proxy.GpuArbiter(low_idle_wait_s=0.0)
        order: list[str] = []
        low1_holding = threading.Event()
        release_low1 = threading.Event()
        ticket_ready = threading.Event()
        ticket_box: list[str] = []

        def low1():
            with arb.acquire("low"):
                order.append("low1")
                low1_holding.set()
                release_low1.wait(timeout=2.0)

        def low2():
            low1_holding.wait(timeout=2.0)
            with arb.acquire("low"):
                order.append("low2")

        def high_ticket():
            low1_holding.wait(timeout=2.0)
            time.sleep(0.05)  # let low2 queue first
            tid = arb.reserve_ticket("high", ttl_s=5.0)
            ticket_box.append(tid)
            ticket_ready.set()
            with arb.redeem_or_acquire(tid, "high"):
                order.append("high_redeemed")

        t1, t2, th = threading.Thread(target=low1), threading.Thread(target=low2), threading.Thread(target=high_ticket)
        t1.start(); t2.start(); th.start()
        low1_holding.wait(timeout=2.0)
        time.sleep(0.1)
        release_low1.set()
        self.assertTrue(ticket_ready.wait(timeout=2.0))
        th.join(timeout=2.0); t2.join(timeout=2.0); t1.join(timeout=2.0)
        self.assertEqual(order, ["low1", "high_redeemed", "low2"])

    def test_unredeemed_ticket_auto_expires_and_release_works(self):
        arb = proxy.GpuArbiter(low_idle_wait_s=0.0)
        t1 = arb.reserve_ticket("high", ttl_s=10.0)
        self.assertTrue(arb.status()["ticket_reserved"])
        self.assertTrue(arb.release_ticket(t1))
        self.assertFalse(arb.status()["busy"])

        # Auto-expiry prevents deadlock if a caller crashes before redeeming.
        now = [100.0]
        arb2 = proxy.GpuArbiter(low_idle_wait_s=0.0, clock=lambda: now[0])
        arb2.reserve_ticket("high", ttl_s=1.0)
        self.assertTrue(arb2.status()["busy"])
        now[0] = 102.0
        self.assertFalse(arb2.status()["busy"])
        with arb2.acquire("low"):
            self.assertEqual(arb2.status()["holder"], "low")

    def test_ticket_waits_for_external_direct_ollama_busy(self):
        checks = {"n": 0}

        def ext_busy():
            checks["n"] += 1
            return checks["n"] < 3  # busy for first 2 polls, then free

        arb = proxy.GpuArbiter(
            low_idle_wait_s=0.0,
            external_busy=ext_busy,
            external_poll_s=0.03,
            external_max_wait_s=2.0,
        )
        t0 = time.monotonic()
        tid = arb.reserve_ticket("high", ttl_s=5.0)
        waited = time.monotonic() - t0
        self.assertGreaterEqual(checks["n"], 3)
        self.assertGreaterEqual(waited, 0.05)
        self.assertTrue(arb.release_ticket(tid))

    def test_ticket_releases_slot_if_external_poll_aborts(self):
        def aborting_busy():
            raise KeyboardInterrupt("simulated disconnect")

        arb = proxy.GpuArbiter(
            low_idle_wait_s=0.0,
            external_busy=aborting_busy,
            external_poll_s=0.02,
            external_max_wait_s=1.0,
        )
        with self.assertRaises(KeyboardInterrupt):
            arb.reserve_ticket("high", ttl_s=5.0)
        self.assertFalse(arb.status()["busy"])
        with arb.acquire("low"):
            self.assertEqual(arb.status()["holder"], "low")


class ClientDisconnectGuardTest(unittest.TestCase):
    def test_abort_on_client_disconnect_unblocks_hung_upstream(self):
        import socket
        from http.client import HTTPConnection, HTTPException

        # Simulated client <-> proxy socketpair (closing client_peer puts proxy_end into CLOSE-WAIT)
        proxy_end, client_peer = socket.socketpair()
        # Simulated hung upstream server that accepts but never replies
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        port = srv.getsockname()[1]
        srv.listen(1)
        accepted = []

        def _accept():
            conn, _ = srv.accept()
            accepted.append(conn)

        at = threading.Thread(target=_accept, daemon=True)
        at.start()

        upstream = HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            t0 = time.monotonic()
            # Close client peer shortly after upstream request blocks
            def _drop_client():
                time.sleep(0.1)
                client_peer.close()

            threading.Thread(target=_drop_client, daemon=True).start()
            with self.assertRaises((OSError, HTTPException)):
                with proxy.abort_on_client_disconnect(proxy_end, upstream, poll_s=0.05):
                    upstream.request("POST", "/v1/responses", body=b"{}")
                    upstream.getresponse()
            elapsed = time.monotonic() - t0
            self.assertLess(elapsed, 1.5, "hung upstream was not aborted promptly on client disconnect")
        finally:
            upstream.close()
            proxy_end.close()
            try:
                client_peer.close()
            except OSError:
                pass
            for c in accepted:
                c.close()
            srv.close()


if __name__ == "__main__":
    unittest.main()
