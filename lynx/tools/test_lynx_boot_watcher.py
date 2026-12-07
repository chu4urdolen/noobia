"""Offline tests for the Lynx boot watcher polling contract (no Lynx, no network).

Contract (Banshee + Gwyn, 2026-12-04, Council #2 item 8):
- the SSH attempt itself is the check; no bare TCP probes;
- Alpine up -> 45 s cadence, :22 is never touched;
- a Wi-Fi jitter (1-2 lost cycles) never reaches the BusyBox stage;
- only 3 consecutive :2222 failures open the :22 bootstrap path;
- a confirmed (live) Lynx is never re-patched, even with a stale phase file.
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lynx_boot_watcher as bw  # noqa: E402

BOOT_ID = "1f727d50-1111-2222-3333-444455556666"  # 36 chars, like a real boot_id


class PollOnceTest(unittest.TestCase):
    def test_contract_constants(self):
        self.assertEqual(bw.ALPINE_INTERVAL_S, 45.0)
        self.assertEqual(bw.BUSYBOX_INTERVAL_S, 5.0)
        self.assertEqual(bw.MISSING_BEFORE_BUSYBOX, 3)

    def test_alpine_up_never_touches_port_22(self):
        calls = []
        def ssh(port, command, timeout=15):
            calls.append((port, command))
            return (0, BOOT_ID) if port == 2222 else (1, "refused")
        with mock.patch.object(bw, "run_ssh", side_effect=ssh):
            last, missing = bw.poll_once(None, 0)
        self.assertEqual((last, missing), (BOOT_ID, 0))
        self.assertEqual([p for p, _ in calls], [2222])

    def test_transient_jitter_holds_before_busybox(self):
        calls = []
        def ssh(port, command, timeout=15):
            calls.append(port)
            return (1, "timeout")
        with mock.patch.object(bw, "run_ssh", side_effect=ssh):
            _, missing = bw.poll_once(None, 0)
            self.assertEqual(missing, 1)
            _, missing = bw.poll_once(None, 1)
            self.assertEqual(missing, 2)
        self.assertEqual(calls, [2222, 2222])  # :22 was never touched

    def test_three_strikes_open_the_bootstrap_stage_and_confirm(self):
        calls = []
        def ssh(port, command, timeout=15):
            calls.append((port, command))
            if port == 2222:
                return (1, "timeout")
            if "phase" in command:
                return (0, "SSH_READY_WAITING_FOR_PINNED_HOST")
            if "test -f" in command:
                return (1, "no such file")          # host not confirmed yet
            if "V55_NO_OUTER_SHUTDOWN_TIMER" in command:
                return (0, "LEGACY")                 # V53 image
            if "session-token" in command:
                return (0, "a" * 32)                 # her pinned token
            if "host-confirmed" in command:
                return (0, "")                       # ack write ok
            return (0, "")                           # the early-guard patch
        with mock.patch.object(bw, "run_ssh", side_effect=ssh):
            last, missing = bw.poll_once(None, 2)    # the 3rd consecutive failure
        self.assertEqual(missing, 3)
        self.assertIn(22, [p for p, _ in calls])
        self.assertTrue(any("host-confirmed.tmp" in c for p, c in calls))
        self.assertTrue(any("sed -i" in c for p, c in calls))  # patched while UNconfirmed

    def test_confirmed_live_lynx_is_never_repatched(self):
        # Banshee's regression (2026-12-04): jitter -> :22 fallback -> sed patch
        # storms on a live Alpine Lynx (journald 14:10-16:48). The stale phase
        # file plus an existing host-confirmed must be a no-op, patch included.
        calls = []
        def ssh(port, command, timeout=15):
            calls.append((port, command))
            if port == 2222:
                return (1, "timeout")
            if "phase" in command:
                return (0, "SSH_READY_WAITING_FOR_PINNED_HOST")
            if "test -f" in command:
                return (0, "")                       # host-confirmed exists
            return (1, "must not be reached")
        with mock.patch.object(bw, "run_ssh", side_effect=ssh):
            _, missing = bw.poll_once(None, 2)
        self.assertEqual(missing, 3)
        self.assertTrue(any("test -f" in c for p, c in calls))
        self.assertFalse(any("sed -i" in c for p, c in calls),
                         "a confirmed Lynx must never be re-patched")

    def test_v55_image_skips_early_guard_patch_and_logs(self):
        calls = []
        def ssh(port, command, timeout=15):
            calls.append((port, command))
            if port == 2222:
                return (1, "timeout")
            if "phase" in command:
                return (0, "SSH_READY_WAITING_FOR_PINNED_HOST")
            if "test -f" in command:
                return (1, "no such file")
            if "V55_NO_OUTER_SHUTDOWN_TIMER" in command:
                return (0, "V55")
            if "session-token" in command:
                return (0, "a" * 32)
            if "host-confirmed" in command:
                return (0, "")
            return (1, f"unexpected command: {command}")
        with mock.patch.object(bw, "run_ssh", side_effect=ssh), \
             self.assertLogs(bw.logger, level="INFO") as cm:
            _, missing = bw.poll_once(None, 2)
        self.assertEqual(missing, 3)
        self.assertFalse(any("sed -i" in c for p, c in calls),
                         "V55 must never receive patch_early_thermal_guards")
        self.assertTrue(any("host-confirmed.tmp" in c for p, c in calls))
        self.assertTrue(any("skipping early thermal guard patch" in m for m in cm.output))

    def test_init_check_failure_does_not_patch_and_retries_next_poll(self):
        calls = []
        init_responses = iter([(1, "ssh timeout"), (0, "garbage"), (0, "V55")])
        def ssh(port, command, timeout=15):
            calls.append((port, command))
            if port == 2222:
                return (1, "timeout")
            if "phase" in command:
                return (0, "SSH_READY_WAITING_FOR_PINNED_HOST")
            if "test -f" in command:
                return (1, "no such file")
            if "V55_NO_OUTER_SHUTDOWN_TIMER" in command:
                return next(init_responses)
            if "session-token" in command:
                return (0, "a" * 32)
            if "host-confirmed" in command:
                return (0, "")
            return (1, f"unexpected command: {command}")
        with mock.patch.object(bw, "run_ssh", side_effect=ssh):
            bw.poll_once(None, 2)  # ssh error -> no patch, no confirm
            self.assertFalse(any("sed -i" in c for _, c in calls))
            self.assertFalse(any("host-confirmed.tmp" in c for _, c in calls))
            bw.poll_once(None, 3)  # unexpected output -> no patch, no confirm
            self.assertFalse(any("sed -i" in c for _, c in calls))
            self.assertFalse(any("host-confirmed.tmp" in c for _, c in calls))
            bw.poll_once(None, 4)  # retry succeeds as V55 -> confirms without patching
            self.assertFalse(any("sed -i" in c for _, c in calls))
            self.assertTrue(any("host-confirmed.tmp" in c for _, c in calls))

    def test_counter_resets_when_alpine_returns(self):
        with mock.patch.object(bw, "run_ssh",
                               side_effect=lambda *a, **k: (0, BOOT_ID)):
            last, missing = bw.poll_once(None, 2)
        self.assertEqual((last, missing), (BOOT_ID, 0))


class MainLoopTest(unittest.TestCase):
    def test_alpine_up_runs_the_quiet_45s_cadence(self):
        sleeps = []
        def sleep(s):
            sleeps.append(s)
            if len(sleeps) >= 3:
                raise RuntimeError("stop")
        with mock.patch.object(bw, "poll_once", side_effect=lambda l, m: (BOOT_ID, 0)), \
             mock.patch("time.sleep", side_effect=sleep), \
             mock.patch.object(bw, "setup_logging"):
            with self.assertRaises(RuntimeError):
                bw.main()
        self.assertEqual(sleeps, [45.0, 45.0, 45.0])

    def test_down_window_drops_to_5s_and_recovers(self):
        sleeps = []
        sequence = iter([(None, 1), (None, 2), (None, 3), (BOOT_ID, 0), (BOOT_ID, 0)])
        def sleep(s):
            sleeps.append(s)
            if len(sleeps) >= 5:
                raise RuntimeError("stop")
        with mock.patch.object(bw, "poll_once", side_effect=lambda l, m: next(sequence)), \
             mock.patch("time.sleep", side_effect=sleep), \
             mock.patch.object(bw, "setup_logging"):
            with self.assertRaises(RuntimeError):
                bw.main()
        self.assertEqual(sleeps, [5.0, 5.0, 5.0, 45.0, 45.0])


if __name__ == "__main__":
    unittest.main()
