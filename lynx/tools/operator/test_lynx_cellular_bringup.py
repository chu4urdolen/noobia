#!/usr/bin/env python3
"""Offline unit tests for lynx_cellular_bringup.py (CCCI module load order & Principle 10)."""

from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import lynx_cellular_bringup as bringup  # noqa: E402


class _FakeProc:
    def __init__(self, rc: int = 0, stderr: str = ""):
        self.returncode = rc
        self.stdout = ""
        self.stderr = stderr


class CellularBringupTest(unittest.TestCase):
    def test_loads_five_ccci_modules_in_exact_stock_vendor_dlkm_order(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mdir = tmp / "modules"
            mdir.mkdir()
            for mod in bringup.CCCI_BASE_MODULES:
                (mdir / f"{mod}.ko").write_bytes(b"ELF")
            pmod = tmp / "proc_modules"
            pmod.write_text("ccci_util_lib 12345 0 - Live 0x0\n", encoding="utf-8")

            calls = []
            def fake_run(cmd, **kwargs):
                calls.append((cmd, kwargs.get("timeout")))
                return _FakeProc(0)

            pdir = tmp / "display"
            pdir.mkdir()
            for _, f in bringup.CCCI_PREREQ_MODULES:
                (pdir / f).write_bytes(b"ELF")
            res = bringup.ensure_ccci_modules(modules_dir=mdir, proc_modules=pmod, run=fake_run, prereq_dir=pdir)
            # mtk_dvfsrc (+ regulator) first: ccci_dpmaif needs its symbol (#910), as in stock first stage.
            expected_order = ["mtk-dvfsrc", "mtk-dvfsrc-regulator",
                              "ccci_md_clk", "ccci_rtc", "ccci_fsm_scp", "ccci_ccif", "ccci_dpmaif"]
            self.assertEqual([Path(c[0][1]).stem for c in calls], expected_order)
            self.assertTrue(all(t == bringup.INSMOD_TIMEOUT_S for _, t in calls))
            self.assertEqual(res["ccci_dpmaif"], "loaded")
            self.assertEqual(res["mtk_dvfsrc"], "loaded")

    def test_dvfsrc_already_loaded_by_display_is_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mdir = tmp / "modules"
            mdir.mkdir()
            for mod in bringup.CCCI_BASE_MODULES:
                (mdir / f"{mod}.ko").write_bytes(b"ELF")
            pmod = tmp / "proc_modules"
            pmod.write_text("mtk_dvfsrc 1 1 - Live 0x0\nmtk_dvfsrc_regulator 1 0 - Live 0x0\n", encoding="utf-8")
            calls = []
            res = bringup.ensure_ccci_modules(modules_dir=mdir, proc_modules=pmod,
                                              run=lambda c, **k: calls.append(c) or _FakeProc(0),
                                              prereq_dir=tmp / "nope")
            self.assertEqual(res["mtk_dvfsrc"], "already_loaded")
            self.assertFalse(any("dvfsrc" in c[1] for c in calls))

    def test_skips_already_loaded_and_handles_missing_or_failed_gracefully(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mdir = tmp / "modules"
            mdir.mkdir()
            for mod in ("ccci_fsm_scp", "ccci_md_clk", "ccci_ccif", "ccci_dpmaif"):
                (mdir / f"{mod}.ko").write_bytes(b"ELF")
            # ccci_rtc intentionally missing; ccci_fsm_scp already loaded
            pmod = tmp / "proc_modules"
            pmod.write_text("ccci_fsm_scp 100 0 - Live 0x0\n", encoding="utf-8")

            def fake_run(cmd, **kwargs):
                if "ccci_ccif.ko" in cmd[1]:
                    return _FakeProc(1, stderr="File exists")
                return _FakeProc(0)

            res = bringup.ensure_ccci_modules(modules_dir=mdir, proc_modules=pmod, run=fake_run,
                                              prereq_dir=tmp / "nope")
            self.assertEqual(res["mtk_dvfsrc"], "missing")
            self.assertEqual(res["ccci_fsm_scp"], "already_loaded")
            self.assertEqual(res["ccci_md_clk"], "loaded")
            self.assertEqual(res["ccci_rtc"], "missing")
            self.assertEqual(res["ccci_ccif"], "failed:1")
            self.assertEqual(res["ccci_dpmaif"], "loaded")

    def test_amms_fix_prefers_ccci_modules_dir(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            mdir = tmp / "modules"
            mdir.mkdir()
            ko = mdir / "lynx_amms_fix.ko"
            ko.write_bytes(b"ELF")
            pmod = tmp / "proc_modules"
            pmod.write_text("ccci_util_lib 100 0 - Live 0x0\n", encoding="utf-8")
            ksym = tmp / "kallsyms"
            ksym.write_text(
                "ffffffc001000000 D sib_info\t[ccci_util_lib]\n"
                "ffffffc001000010 D smem_amms_pos_size\t[ccci_util_lib]\n",
                encoding="utf-8",
            )
            seen = []
            def fake_run(cmd, **kwargs):
                seen.append(cmd)
                return _FakeProc(0)

            ok = bringup.ensure_amms_fix(modules_dir=mdir, proc_modules=pmod, kallsyms=ksym, run=fake_run)
            self.assertTrue(ok)
            self.assertEqual(seen[0][0], "insmod")
            self.assertEqual(seen[0][1], str(ko))
            self.assertIn("sib_info_addr=0xffffffc001000000", seen[0])
            self.assertIn("smem_amms_pos_size_addr=0xffffffc001000010", seen[0])

    def test_disable_switch_exits_quietly(self):
        with tempfile.TemporaryDirectory() as td:
            sw = Path(td) / "cellular.disable"
            sw.write_text("", encoding="utf-8")
            self.assertEqual(bringup.main(disable_switch=sw), 0)

    def test_principle_10_no_reboot_or_poweroff(self):
        src = (HERE / "lynx_cellular_bringup.py").read_text(encoding="utf-8")
        forbidden = re.compile(r"(?m)^\s*[\"']?(?:/sbin/)?(?:reboot|poweroff|openrc-shutdown|halt|shutdown)\b")
        self.assertIsNone(forbidden.search(src))

    def test_epdn_only_when_data_does_not_flow_or_switch_is_set(self):
        with tempfile.TemporaryDirectory() as td:
            switch = Path(td) / "always"
            sent = []
            send = lambda cmd: sent.append(cmd) or ["OK"]
            self.assertFalse(bringup.notify_interface_up(send, "ccmni0", switch, flows=lambda i: True))
            self.assertEqual(sent, [])
            self.assertTrue(bringup.notify_interface_up(send, "ccmni0", switch, flows=lambda i: False))
            self.assertEqual(sent, ['AT+EPDN=1,"ifst",1'])
            switch.touch()
            self.assertTrue(bringup.notify_interface_up(send, "ccmni0", switch, flows=lambda i: True))
            self.assertEqual(len(sent), 2)

    def test_data_flows_survives_a_missing_or_hung_ping(self):
        def hung(*a, **k):
            raise subprocess.TimeoutExpired("ping", 15)
        self.assertFalse(bringup.data_flows("ccmni0", run=hung))

    def test_conf_refuses_world_readable_and_reads_0600(self):
        with tempfile.TemporaryDirectory() as td:
            conf = Path(td) / "cellular.conf"
            conf.write_text("SIM_PIN=1234\nAPN=internet.example\n", encoding="utf-8")
            conf.chmod(0o644)
            self.assertEqual(bringup.load_cellular_conf(conf), {})
            conf.chmod(0o600)
            self.assertEqual(bringup.load_cellular_conf(conf), {"pin": "1234", "apn": "internet.example"})

    def test_sim_pin_sends_nothing_when_unconfigured(self):
        with tempfile.TemporaryDirectory() as td:
            latch = Path(td) / "pin_failed"
            sent = []
            def fake_send(cmd):
                sent.append(cmd)
                return ["+CPIN: SIM PIN", "OK"] if cmd == "AT+CPIN?" else ["ERROR"]
            ok = bringup.unlock_sim_if_needed(fake_send, pin=None, latch_path=latch)
            self.assertFalse(ok)
            self.assertEqual(sent, ["AT+CPIN?"])
            self.assertFalse(latch.exists())

    def test_sim_pin_latches_after_one_failure_and_never_retries(self):
        with tempfile.TemporaryDirectory() as td:
            latch = Path(td) / "pin_failed"
            sent = []
            def fake_send(cmd):
                sent.append(cmd)
                if cmd == "AT+CPIN?":
                    return ["+CPIN: SIM PIN", "OK"]
                return ["+CME ERROR: 16"]
            # First attempt fails -> writes latch
            self.assertFalse(bringup.unlock_sim_if_needed(fake_send, pin="9999", latch_path=latch))
            self.assertTrue(latch.is_file())
            self.assertEqual(sent, ["AT+CPIN?", 'AT+CPIN="9999"'])

            # Second attempt (next boot) -> latch blocks any PIN send!
            sent.clear()
            self.assertFalse(bringup.unlock_sim_if_needed(fake_send, pin="9999", latch_path=latch))
            self.assertEqual(sent, ["AT+CPIN?"])

    def test_sim_pin_unlock_ok_does_not_latch(self):
        with tempfile.TemporaryDirectory() as td:
            latch = Path(td) / "pin_failed"
            sent = []
            def fake_send(cmd):
                sent.append(cmd)
                if cmd == "AT+CPIN?":
                    return ["+CPIN: SIM PIN", "OK"]
                return ["OK"]
            self.assertTrue(bringup.unlock_sim_if_needed(fake_send, pin="1234", latch_path=latch))
            self.assertEqual(sent, ["AT+CPIN?", 'AT+CPIN="1234"'])
            self.assertFalse(latch.exists())

    def test_pin_never_leaks_in_logs_or_latch_even_with_echo(self):
        import io
        from contextlib import redirect_stdout

        with tempfile.TemporaryDirectory() as td:
            latch = Path(td) / "pin_failed"
            secret = "7391"

            def fake_send_with_echo(cmd):
                if cmd == "AT+CPIN?":
                    return ["AT+CPIN?", "+CPIN: SIM PIN", "OK"]
                return [cmd, "+CME ERROR: 16"]

            buf = io.StringIO()
            with redirect_stdout(buf):
                ok = bringup.unlock_sim_if_needed(fake_send_with_echo, pin=secret, latch_path=latch)
            self.assertFalse(ok)
            logged = buf.getvalue()
            latched = latch.read_text(encoding="utf-8")
            self.assertNotIn(secret, logged)
            self.assertNotIn(secret, latched)
            self.assertIn("<redacted>", logged)
            self.assertIn("<redacted>", latched)
            self.assertNotIn(secret, bringup.redact_secrets(f'AT+CPIN="{secret}"'))
            self.assertNotIn(secret, bringup.redact_secrets(f"AT+CPIN={secret}"))

    def _make_fake_proc(self, root: Path, comms: list[str]) -> Path:
        proc = root / "proc"
        proc.mkdir(exist_ok=True)
        for idx, name in enumerate(comms, start=100):
            p = proc / str(idx)
            p.mkdir(exist_ok=True)
            (p / "comm").write_text(name + "\n", encoding="utf-8")
        return proc

    def test_gate_refuses_when_ccci_mdinit_running_and_exits_quietly(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            pmod = tmp / "proc_modules"
            pmod.write_text("ccci_md_all 100 0 - Live 0x0\n", encoding="utf-8")
            proc = self._make_fake_proc(tmp, ["init", "ccci_mdinit"])
            boot = tmp / "boot"
            boot.write_text("md1:0\n", encoding="utf-8")
            emitted = []
            rc = bringup.main(
                disable_switch=tmp / "none.disable",
                proc_modules=pmod,
                proc_root=proc,
                boot_path=boot,
                emit_fn=lambda p, ev, f, txt: emitted.append((p, ev, f, txt)),
            )
            self.assertEqual(rc, 0)
            self.assertEqual(len(emitted), 1)
            self.assertEqual(emitted[0][1], "insmod.refused")
            self.assertEqual(emitted[0][2]["reason"], "daemon_running")
            self.assertIn("ccci_mdinit", emitted[0][2]["daemons"])

    def test_gate_refuses_when_ccci_rpcd_running_and_exits_quietly(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            pmod = tmp / "proc_modules"
            pmod.write_text("ccci_md_all 100 0 - Live 0x0\n", encoding="utf-8")
            proc = self._make_fake_proc(tmp, ["ccci_rpcd"])
            boot = tmp / "boot"
            boot.write_text("md1:0\n", encoding="utf-8")
            emitted = []
            allowed, reason = bringup.check_ccci_insmod_gate(
                proc_modules=pmod, proc_root=proc, boot_path=boot,
                emit_fn=lambda p, ev, f, txt: emitted.append((p, ev, f, txt)),
            )
            self.assertFalse(allowed)
            self.assertEqual(reason, "daemon_running")
            self.assertIn("ccci_rpcd", emitted[0][2]["daemons"])

    def test_gate_refuses_when_md1_is_not_zero(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            pmod = tmp / "proc_modules"
            pmod.write_text("ccci_md_all 100 0 - Live 0x0\n", encoding="utf-8")
            proc = self._make_fake_proc(tmp, ["init"])
            for state in ("md1:1", "md1:2", "md1:4"):
                boot = tmp / f"boot_{state[-1]}"
                boot.write_text(state + "\n", encoding="utf-8")
                emitted = []
                allowed, reason = bringup.check_ccci_insmod_gate(
                    proc_modules=pmod, proc_root=proc, boot_path=boot,
                    emit_fn=lambda p, ev, f, txt: emitted.append((p, ev, f, txt)),
                )
                self.assertFalse(allowed, state)
                self.assertEqual(reason, "md1_not_idle")
                self.assertEqual(emitted[0][2]["md1"], state[-1])

    def test_gate_allows_clean_md1_zero_or_all_loaded(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            pmod = tmp / "proc_modules"
            pmod.write_text("ccci_md_all 100 0 - Live 0x0\n", encoding="utf-8")
            proc = self._make_fake_proc(tmp, ["init"])
            boot = tmp / "boot"
            boot.write_text("md1:0\n", encoding="utf-8")
            allowed, reason = bringup.check_ccci_insmod_gate(
                proc_modules=pmod, proc_root=proc, boot_path=boot,
                emit_fn=lambda *a: self.fail("should not emit"),
            )
            self.assertTrue(allowed)
            self.assertEqual(reason, "ok")

            # Also passes when all 5 modules are already loaded even if md1:4 + daemons running
            pmod.write_text("\n".join(f"{m} 100 0 - Live 0x0" for m in bringup.CCCI_BASE_MODULES) + "\n", encoding="utf-8")
            proc_busy = self._make_fake_proc(tmp, ["ccci_mdinit", "ccci_rpcd"])
            boot.write_text("md1:4\n", encoding="utf-8")
            allowed2, reason2 = bringup.check_ccci_insmod_gate(
                proc_modules=pmod, proc_root=proc_busy, boot_path=boot,
                emit_fn=lambda *a: self.fail("should not emit"),
            )
            self.assertTrue(allowed2)
            self.assertEqual(reason2, "already_loaded")

    def test_apn_is_redacted_in_commands_and_echoes(self):
        apn = "internet.secret-carrier.bg"
        self.assertNotIn(apn, bringup.redact_secrets(f'AT+CGDCONT=1,"IP","{apn}"'))
        self.assertNotIn(apn, bringup.redact_secrets(f'+CGDCONT: 1,"IP","{apn}"'))
        self.assertIn("<redacted>", bringup.redact_secrets(f'AT+CGDCONT=1,"IP","{apn}"'))

    def test_parse_eif_interface_maps_id_mod_100(self):
        self.assertEqual(bringup.parse_eif_interface(['+EIF: 100, "ifup", "10.0.0.1"', "OK"]), "ccmni0")
        self.assertEqual(bringup.parse_eif_interface(['+EIF: 101, ifup, ...', "OK"]), "ccmni1")
        self.assertEqual(bringup.parse_eif_interface(['+EIF: 504, "ifup", ...', "OK"]), "ccmni4")
        self.assertEqual(bringup.parse_eif_interface(["OK"]), "ccmni0")

    def test_gate_detects_daemon_via_cmdline_when_comm_is_linker64(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            proc = tmp / "proc"
            p = proc / "4242"
            p.mkdir(parents=True)
            (p / "comm").write_text("linker64\n", encoding="utf-8")
            (p / "cmdline").write_bytes(b"/var/lib/noobia/ccci/bin/linker64\x00/var/lib/noobia/ccci/bin/ccci_mdinit\x000\x00")
            self.assertEqual(bringup.running_ccci_daemons(proc), ["ccci_mdinit"])


if __name__ == "__main__":
    unittest.main()
