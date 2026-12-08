#!/usr/bin/env python3
"""T2 Resilience Test Suite for Lynx (Council #1, 2026-12-04).

Exercises all six failure modes + Principle 10 quiescence + clean recovery
(exiting quiescence back to active, draining the agent queue cleanly, and
preserving SQLite WAL private notes / journal integrity).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

AUTONOMY_DIR = Path("/noobia/common/autonomy")
os.environ.setdefault("NOOBIA_AUTONOMY_DIR", str(AUTONOMY_DIR))
AGENT_DIR = AUTONOMY_DIR / "agent"
MEMORY_DIR = AUTONOMY_DIR / "memory"
SENSES_DIR = Path("/noobia/lynx/senses")
T2_DIR = Path(__file__).resolve().parent

for p in (str(AUTONOMY_DIR), str(AGENT_DIR), str(MEMORY_DIR),
          str(SENSES_DIR / "common"), str(SENSES_DIR / "nexus"),
          str(SENSES_DIR / "power"), str(SENSES_DIR / "wifi")):
    if p not in sys.path:
        sys.path.insert(0, p)

import autonomyd  # noqa: E402
import harness as harness_mod  # noqa: E402
import journal_db  # noqa: E402
import jobqueue  # noqa: E402
import lynx_sense_nexus  # noqa: E402
import lynx_sense_power  # noqa: E402
import lynx_sense_wifi  # noqa: E402
import notes as notes_mod  # noqa: E402
import store as memory_store_mod  # noqa: E402
import trigger as trigger_mod  # noqa: E402
import worker  # noqa: E402


def _make_fake_sysfs(tmp: Path, *, cap: int = 70, cur: int = 200,
                     bat_temp: int = 33000, soc_temp: int = 45000):
    snap = tmp / "battery_snapshot"
    snap.write_text(
        f"gauge_device_type=42495\n"
        f"capacity_percent={cap}\n"
        f"capacity_error=0\n"
        f"gauge_current_ma_signed={cur}\n"
        f"current_error=0\n"
        f"temperature_millidegrees_celsius={bat_temp}\n"
        f"temperature_error=0\n",
        encoding="utf-8",
    )
    thermal = tmp / "thermal"
    z0 = thermal / "thermal_zone0"
    z0.mkdir(parents=True, exist_ok=True)
    (z0 / "type").write_text("soc_max\n", encoding="utf-8")
    (z0 / "temp").write_text(f"{soc_temp}\n", encoding="utf-8")
    return snap, thermal


class TestMode1NexusDown(unittest.TestCase):
    """Failure mode 1: Nexus down -> quiesce/wait -> recover & drain."""

    def test_nexus_sense_transitions_and_recovery(self):
        with tempfile.TemporaryDirectory() as td:
            sf = str(Path(td) / "nexus.json")
            # Baseline up
            res, code = lynx_sense_nexus.run(state_file=sf, probe_fn=lambda h, p: True, now=100)
            self.assertEqual(code, 0)
            self.assertEqual(res["emitted"], [])
            # First failure: hysteresis holds
            res, _ = lynx_sense_nexus.run(state_file=sf, probe_fn=lambda h, p: False, now=110)
            self.assertEqual(res["emitted"], [])
            # Second failure: emits unreachable
            res, _ = lynx_sense_nexus.run(state_file=sf, probe_fn=lambda h, p: False, now=120)
            self.assertEqual(len(res["emitted"]), 1)
            self.assertIn("nexus unreachable", res["emitted"][0])
            # Recovery: emits reachable
            res, _ = lynx_sense_nexus.run(state_file=sf, probe_fn=lambda h, p: True, now=130)
            self.assertEqual(len(res["emitted"]), 1)
            self.assertIn("nexus reachable", res["emitted"][0])

    def test_worker_pauses_when_nexus_down_and_drains_on_recovery(self):
        with tempfile.TemporaryDirectory() as td:
            qdir = Path(td) / "jobs"
            q = jobqueue.JobQueue(qdir)
            q.create_job("SENSE: You felt a gentle tap.", event_ids=["ev1"])
            q.create_job("SENSE: The room got brighter.", event_ids=["ev2"])

            s = worker.WorkerSettings(
                name="lynx",
                jobs=qdir,
                power_mode=Path(td) / "power-mode",
                backends=[{"tier": "nexus", "base_url": "http://127.0.0.1:9/v1", "key_path": None}],
            )
            worker.use(s)
            # Nexus unreachable -> inference_ready() False; jobs stay pending
            self.assertFalse(worker.inference_ready())
            self.assertEqual(len(list(qdir.glob("*.pending"))), 2)

            # Nexus returns healthy -> claim_next coalesces and drains cleanly
            class _Resp:
                status = 200
                def __enter__(self): return self
                def __exit__(self, *a): return False

            with mock.patch("urllib.request.urlopen", return_value=_Resp()):
                self.assertTrue(worker.inference_ready())
            claimed = q.claim_next(coalesce_sense=True)
            self.assertIsNotNone(claimed)
            jid, prompt = claimed
            self.assertIn("gentle tap", prompt)
            self.assertIn("brighter", prompt)
            self.assertEqual(set(q.get_event_ids(jid)), {"ev1", "ev2"})
            q.finish(jid, True, "I noticed both!")
            self.assertEqual(list(qdir.glob("*.pending")), [])
            self.assertEqual(list(qdir.glob("*.running")), [])

    def test_stale_council_presence_never_mutes_lynx(self):
        with tempfile.TemporaryDirectory() as td:
            pf = Path(td) / "presence.json"
            pf.write_text(json.dumps({"heartbeat": time.time() - 300, "council": 1}), encoding="utf-8")
            check = autonomyd._make_council_hold_checker(str(pf), cache_s=0.0, fresh_s=120.0)
            self.assertFalse(check())


class TestMode2QwenBusy(unittest.TestCase):
    """Failure mode 2: Qwen queue busy -> hold window -> flush on idle."""

    def test_chunker_holds_while_gpu_busy_and_flushes_on_idle(self):
        busy = [True]
        ch = trigger_mod.Chunker(
            window_s=10.0,
            priority_mode="sum",
            priority_threshold=20,
            is_busy=lambda: busy[0],
        )
        out = ch.feed("NOOBIA P20 touch tap | Someone tapped your screen", now=1.0)
        self.assertEqual(out, [])
        self.assertEqual(ch.tick(now=15.0), [])
        # GPU frees up -> tick immediately flushes accumulated window
        busy[0] = False
        flushed = ch.tick(now=16.0)
        self.assertEqual(len(flushed), 1)
        self.assertEqual(len(flushed[0]["lines"]), 1)

    def test_gpu_busy_checker_fails_open_when_unreachable(self):
        check = autonomyd._make_gpu_busy_checker("http://127.0.0.1:9/gpu/status", cache_s=0.0, timeout_s=0.2)
        self.assertFalse(check())

    def test_chunker_bounds_buffer_while_gpu_busy(self):
        ch = trigger_mod.Chunker(
            window_s=60.0,
            max_chunk_lines=5,
            max_bytes=4096,
            is_busy=lambda: True,
        )
        for i in range(12):
            self.assertEqual(ch.feed(f"NOOBIA P5 motion tick seq={i} | tick {i}", now=float(i)), [])
        self.assertEqual(len(ch._current), 5)
        self.assertEqual(ch.overflow_count, 7)
        # Most recent lines kept
        self.assertIn("seq=11", ch._current[-1][1]["raw"])


class TestMode3And4BatteryAndThermalQuiescence(unittest.TestCase):
    """Failure modes 3 & 4: Low battery / thermal -> quiesce -> auto-recover with hysteresis."""

    def test_power_sense_low_critical_and_thermal_hysteresis(self):
        with tempfile.TemporaryDirectory() as td:
            sf = str(Path(td) / "power.json")
            # Baseline nominal
            _, code = lynx_sense_power.run(
                state_file=sf, now=100,
                status=lambda: {"battery": {"capacity_percent": 60, "current_mA_signed": -100, "temperature_mC": 32000},
                                "thermal": {"max_mC": 36000}},
            )
            self.assertEqual(code, 0)
            # Drop to low battery + hot SoC (>= 50 C)
            res, _ = lynx_sense_power.run(
                state_file=sf, now=110,
                status=lambda: {"battery": {"capacity_percent": 12, "current_mA_signed": -150, "temperature_mC": 39000},
                                "thermal": {"max_mC": 52000}},
            )
            joined = "\n".join(res["emitted"])
            self.assertIn("battery.critical", joined)
            self.assertIn("thermal.hot", joined)

    def test_quiescence_recover_script_wakes_guard_saving_only(self):
        script = T2_DIR / "lynx_quiescence_recover.sh"
        self.assertTrue(script.is_file())
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            pm = tmp / "power-mode"
            disable = tmp / "quiescence.disable"
            snap, thermal = _make_fake_sysfs(tmp, cap=10, cur=150, bat_temp=33000, soc_temp=45000)
            env = dict(os.environ,
                       LYNX_POWER_MODE_FILE=str(pm),
                       LYNX_BATTERY_SNAPSHOT=str(snap),
                       LYNX_THERMAL_ROOT=str(thermal),
                       LYNX_QUIESCENCE_DISABLE=str(disable))

            # 1) Guard saving + battery still 10% -> still_waiting (rc=1)
            pm.write_text("saving low_capacity\n", encoding="utf-8")
            p = subprocess.run(["/bin/sh", str(script), "--once"], env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 1)
            self.assertIn("still_waiting", p.stdout)

            # 2) Guard saving + battery 22% charging + cool -> ready_to_recover (rc=0)
            _make_fake_sysfs(tmp, cap=22, cur=150, bat_temp=34000, soc_temp=48000)
            p = subprocess.run(["/bin/sh", str(script), "--once"], env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0)
            self.assertIn("ready_to_recover", p.stdout)

            # 3) Thermal guard saving + SoC still 60C -> still_waiting (rc=1)
            pm.write_text("saving too warm (66 C)\n", encoding="utf-8")
            _make_fake_sysfs(tmp, cap=70, cur=100, bat_temp=35000, soc_temp=60000)
            p = subprocess.run(["/bin/sh", str(script), "--once"], env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 1)
            self.assertIn("still_waiting", p.stdout)

            # 4) Thermal guard saving + cooled to 50C -> ready_to_recover (rc=0)
            _make_fake_sysfs(tmp, cap=70, cur=100, bat_temp=35000, soc_temp=50000)
            p = subprocess.run(["/bin/sh", str(script), "--once"], env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0)
            self.assertIn("ready_to_recover", p.stdout)

            # 5) Manual saving -> NEVER overridden!
            pm.write_text("saving manual\n", encoding="utf-8")
            p = subprocess.run(["/bin/sh", str(script), "--once"], env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0)
            self.assertIn("idle (not in guard saving mode)", p.stdout)

            # 6) Disable switch honored
            pm.write_text("saving low_capacity\n", encoding="utf-8")
            disable.write_text("", encoding="utf-8")
            p = subprocess.run(["/bin/sh", str(script), "--once"], env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0)
            self.assertIn("disabled", p.stdout)

    def test_worker_pauses_in_saving_and_resumes_in_active(self):
        with tempfile.TemporaryDirectory() as td:
            pm = Path(td) / "power-mode"
            pm.write_text("saving low_capacity\n", encoding="utf-8")
            worker.use(worker.WorkerSettings(name="lynx", power_mode=pm))
            self.assertTrue(worker.is_power_saving())
            self.assertFalse(worker.ready())

            pm.write_text("active\n", encoding="utf-8")
            self.assertFalse(worker.is_power_saving())
            self.assertTrue(worker.ready())

    def test_solitude_and_inspiration_quiesce_on_saving_reason(self):
        for p in (str(SENSES_DIR / "solitude"), str(SENSES_DIR / "inspiration")):
            if p not in sys.path:
                sys.path.insert(0, p)
        import lynx_solitude_service  # noqa: E402
        import lynx_inspiration_service  # noqa: E402
        with tempfile.TemporaryDirectory() as td:
            pm = Path(td) / "power-mode"
            for val in ("saving too warm (66 C)\n", "saving low_capacity\n", "saving manual\n", "power-saving\n"):
                pm.write_text(val, encoding="utf-8")
                self.assertTrue(lynx_solitude_service.is_power_saving(pm), val)
                self.assertTrue(lynx_inspiration_service.is_power_saving(pm), val)
            for val in ("active\n", "debug\n"):
                pm.write_text(val, encoding="utf-8")
                self.assertFalse(lynx_solitude_service.is_power_saving(pm), val)
                self.assertFalse(lynx_inspiration_service.is_power_saving(pm), val)


class TestMode5WifiLoss(unittest.TestCase):
    """Failure mode 5: Wi-Fi drop & DHCP recovery."""

    def test_wifi_sense_down_up_and_rssi_hysteresis(self):
        with tempfile.TemporaryDirectory() as td:
            sf = str(Path(td) / "wifi.json")
            # Baseline up
            lynx_sense_wifi.run(
                state_file=sf, now=100,
                status=lambda: {"wifi": {"carrier": True, "ipv4": "192.168.100.107/24"}},
                link=lambda: {"iface": "wlan0", "ssid": "Noobia", "signal_dbm": -55},
            )
            # Carrier down
            res, _ = lynx_sense_wifi.run(
                state_file=sf, now=110,
                status=lambda: {"wifi": {"carrier": False, "ipv4": None}},
                link=lambda: {"iface": "wlan0", "ssid": None, "signal_dbm": None},
            )
            self.assertTrue(any("wifi link.down" in e for e in res["emitted"]))
            # Carrier back up with weak signal
            res, _ = lynx_sense_wifi.run(
                state_file=sf, now=120,
                status=lambda: {"wifi": {"carrier": True, "ipv4": "192.168.100.107/24"}},
                link=lambda: {"iface": "wlan0", "ssid": "Noobia", "signal_dbm": -80},
            )
            joined = "\n".join(res["emitted"])
            self.assertIn("wifi link.up", joined)
            self.assertIn("wifi rssi.low", joined)

    def test_wifi_recover_script_healthy_and_dhcp_renew(self):
        script = T2_DIR / "lynx_wifi_recover.sh"
        self.assertTrue(script.is_file())
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            sys_net = tmp / "net"
            (sys_net / "wlan0").mkdir(parents=True)
            (sys_net / "wlan0" / "carrier").write_text("1\n", encoding="utf-8")
            ip_state = tmp / "ip_has_addr"
            ip_state.write_text("1", encoding="utf-8")
            calls = tmp / "calls.log"

            fake_ip = tmp / "fake_ip"
            fake_ip.write_text(
                f"#!/bin/sh\n"
                f"if [ \"$(cat {ip_state})\" = 1 ]; then\n"
                f"  echo '    inet 192.168.100.107/24 brd 192.168.100.255 scope global wlan0'\n"
                f"fi\n",
                encoding="utf-8",
            )
            fake_ip.chmod(0o755)

            fake_udhcpc = tmp / "fake_udhcpc"
            fake_udhcpc.write_text(
                f"#!/bin/sh\n"
                f"echo udhcpc >> {calls}\n"
                f"echo 1 > {ip_state}\n",
                encoding="utf-8",
            )
            fake_udhcpc.chmod(0o755)

            env = dict(os.environ,
                       LYNX_SYS_NET=str(sys_net),
                       LYNX_IP_CMD=str(fake_ip),
                       LYNX_UDHCPC_CMD=str(fake_udhcpc),
                       LYNX_WIFI_RECOVER_DISABLE=str(tmp / "disable"),
                       LYNX_PING_CMD="/bin/true",
                       LYNX_WPA_ALIVE_OVERRIDE="1")

            # 1) Healthy -> ok, udhcpc NOT called
            p = subprocess.run(["/bin/sh", str(script), "--once"], env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0)
            self.assertIn("ok", p.stdout)
            self.assertFalse(calls.exists())

            # 2) Carrier=1, IPv4 lost -> runs udhcpc, restores IPv4
            ip_state.write_text("0", encoding="utf-8")
            p = subprocess.run(["/bin/sh", str(script), "--once"], env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0)
            self.assertIn("RECOVERED", p.stdout)
            self.assertIn("udhcpc", calls.read_text(encoding="utf-8"))

    def _link_env(self, tmp, ping):
        (tmp / "net/wlan0").mkdir(parents=True)
        (tmp / "net/wlan0/carrier").write_text("1\n", encoding="utf-8")
        for name, body in (("ip", "echo '    inet 192.168.100.107/24 brd x scope global wlan0'"),
                           ("cli", f'echo "cli $*" >> {tmp}/calls; echo OK'), ("dhcp", f"echo dhcp >> {tmp}/calls"),
                           ("wpa", f"echo wpa >> {tmp}/calls"), ("ping", ping)):
            (tmp / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
            (tmp / name).chmod(0o755)
        return dict(os.environ, LYNX_SYS_NET=str(tmp / "net"), LYNX_IP_CMD=str(tmp / "ip"), LYNX_WPA_CLI=str(tmp / "cli"),
                    LYNX_UDHCPC_CMD=str(tmp / "dhcp"), LYNX_WPA_CMD=str(tmp / "wpa"), LYNX_PING_CMD=str(tmp / "ping"),
                    LYNX_WIFI_RECOVER_DISABLE=str(tmp / "disable"), LYNX_WPA_ALIVE_OVERRIDE="1")

    def _once(self, ping, disable=False):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            env = self._link_env(tmp, ping)
            if disable:
                (tmp / "disable").touch()
            p = subprocess.run(["/bin/sh", str(T2_DIR / "lynx_wifi_recover.sh"), "--once"],
                               env=env, capture_output=True, text=True)
            calls = tmp / "calls"
            return p.returncode, p.stdout, calls.read_text(encoding="utf-8") if calls.exists() else ""

    def test_wifi_recover_connected_but_silent_associates_again(self):
        code, out, calls = self._once("exit 1")
        self.assertEqual(code, 1)
        self.assertIn("no answer", out)
        self.assertEqual(calls, "cli -s /run/lynx -p /run/wpa_supplicant -i wlan0 reassociate\n")
        self.assertIn("association requested", out)

    def test_wifi_recover_leaves_link_alone(self):
        router_silent = 'case "$*" in *192.168.100.106) exit 0;; esac; exit 1'
        for name, ping in (("Nexus answers", router_silent), ("ping cannot run", "exit 2")):
            with self.subTest(name):
                self.assertEqual(self._once(ping)[0::2], (0, ""))
        self.assertEqual(self._once("exit 1", disable=True)[0::2], (0, ""))

    def test_wifi_recover_watch_waits_longer_each_time(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            env = dict(self._link_env(tmp, "exit 1"), LYNX_WIFI_RECOVER_INTERVAL="0.01", LYNX_WIFI_LINK_COOLDOWN_S="1",
                       LYNX_WIFI_LINK_COOLDOWN_MAX_S="2", LYNX_WIFI_COOLDOWN_S="0")
            (tmp / "cli").write_text(f"#!/bin/sh\ndate +%s.%N >> {tmp}/calls\n", encoding="utf-8")
            p = subprocess.Popen(["/bin/sh", str(T2_DIR / "lynx_wifi_recover.sh"), "--watch"], env=env,
                                 stdout=subprocess.DEVNULL, start_new_session=True)
            try:
                time.sleep(6.2)
            finally:
                os.killpg(p.pid, 15)
                p.wait()
            at = [float(x) for x in (tmp / "calls").read_text(encoding="utf-8").split()]
            gaps = [b - a for a, b in zip(at, at[1:])]
            self.assertGreaterEqual(len(gaps), 3)
            for gap, least in zip(gaps, (1, 2, 2)):
                self.assertTrue(least <= gap < least + 0.9, gaps)


class TestMode6RebootAndPrivateNotesIntegrity(unittest.TestCase):
    """Failure mode 6: Reboot/restart recovery, orphan cleanup, and private notes integrity."""

    def test_orphan_running_cleanup_and_pending_drain(self):
        with tempfile.TemporaryDirectory() as td:
            qdir = Path(td) / "jobs"
            q = jobqueue.JobQueue(qdir)
            jid1 = q.create_job("SENSE: Before reboot", event_ids=["e1"])
            claimed = q.claim_next()
            self.assertEqual(claimed[0], jid1)
            # Simulate crash leaving jid1.running and a new jid2.pending
            jid2 = q.create_job("SENSE: After reboot", event_ids=["e2"])
            self.assertTrue((qdir / f"{jid1}.running").exists())

            # Worker startup orphan sweep (matches worker.main())
            for orphan in sorted(qdir.glob("*.running")):
                q.finish(orphan.stem, False, "Worker restarted before completion")
            self.assertEqual(list(qdir.glob("*.running")), [])

            # Pending job drains cleanly
            next_job = q.claim_next()
            self.assertEqual(next_job[0], jid2)
            q.finish(jid2, True, "Awake again")
            self.assertEqual(list(qdir.glob("*.pending")), [])

    def test_private_notes_memory_and_journal_wal_integrity(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # 1) NotesDB
            ndb = tmp / "notes.db"
            ns = notes_mod.NotesDB(str(ndb))
            ns.add_note("private thought alpha", tags="wish")
            ns.add_note("private thought beta", tags="curiosity")
            del ns
            with sqlite3.connect(str(ndb)) as conn:
                self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")
                self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            ns2 = notes_mod.NotesDB(str(ndb))
            self.assertEqual(len(ns2.get_unprocessed(10)), 2)

            # 2) Journal DB
            jdb = tmp / "journal.sqlite3"
            journal_db.add(jdb, "First journal line", day="2026-12-04")
            journal_db.add(jdb, "Second journal line", day="2026-12-04")
            with sqlite3.connect(str(jdb)) as conn:
                self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            entries = journal_db.entries(jdb)
            self.assertEqual(len(entries), 2)

            # 3) MemoryStore
            mdb = tmp / "memory.db"
            ms = memory_store_mod.MemoryStore(str(mdb))
            ms.add_note("remember this", tags="resilience")
            ms.journal_add("Woke up after dark spell", title="recovery")
            ms.set_conversation({"messages": [{"role": "user", "content": "hello"}]}, key="agent")
            del ms
            with sqlite3.connect(str(mdb)) as conn:
                self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")
                self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            ms2 = memory_store_mod.MemoryStore(str(mdb))
            self.assertEqual(len(ms2.notes()), 1)
            self.assertEqual(len(ms2.journal()), 1)
            self.assertIsNotNone(ms2.conversation("agent"))


class TestPrinciple10StaticAudit(unittest.TestCase):
    """Principle 10: zero autonomous reboot/poweroff/shutdown commands in resilience & autonomy code."""

    FORBIDDEN = re.compile(r"(?m)^\s*(?:/sbin/)?(?:reboot|poweroff|openrc-shutdown|halt|shutdown)\b")

    def test_no_autonomous_self_termination_commands(self):
        files = [
            T2_DIR / "lynx_quiescence_recover.sh",
            T2_DIR / "lynx_wifi_recover.sh",
            T2_DIR / "lynx-quiescence-recover.initd",
            T2_DIR / "lynx-wifi-recover.initd",
            AGENT_DIR / "worker.py",
            AUTONOMY_DIR / "autonomyd.py",
            AUTONOMY_DIR / "harness.py",
        ]
        for f in files:
            text = f.read_text(encoding="utf-8")
            self.assertIsNone(
                self.FORBIDDEN.search(text),
                f"Principle 10 violation: forbidden self-termination command in {f}",
            )


if __name__ == "__main__":
    unittest.main()
