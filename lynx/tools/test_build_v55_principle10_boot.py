"""Offline checks for the exact V53-to-V55 boot transformation."""

import gzip
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_v55_principle10_boot as v55
from image_formats import read_boot_v4, read_newc
from ramdisk_codec import decompress


class V55BootTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        candidate = v55.OUT / "nord3-principle10-v55w-untested.img"
        cls.image = candidate.read_bytes()
        cls.parent = v55.PARENT.read_bytes()
        cls.report = json.loads((v55.OUT / "build-result.json").read_text())
        recipe = json.loads((v55.PORT / "known-good-v19/recipe.json").read_text())
        cls.offset = recipe["payload_offset"]
        cls.primary = read_newc(decompress(read_boot_v4(cls.image)["ramdisk"]))
        n = int(cls.primary["etc/lynx/payload-bytes"]["data"].strip())
        cls.supplement = read_newc(gzip.decompress(cls.image[cls.offset:cls.offset+n]))

    def test_receipt_and_scope(self):
        self.assertEqual(len(self.image), 67_108_864)
        self.assertEqual(v55.sha(self.image), self.report["image_sha256"])
        self.assertEqual(v55.sha(self.parent), v55.PARENT_SHA)
        self.assertEqual(self.report["changed_primary_members"],
                         ["bin/boot-proof-reboot", "etc/lynx/payload-bytes",
                          "etc/lynx/payload-sha256", "init"])
        self.assertEqual(self.report["changed_supplement_members"],
                         ["etc/lynx/autonomous-health-local-handoff.sh",
                          "etc/lynx/openrc-handoff-guard.sh",
                          "etc/lynx/persistent-openrc-handoff.sh",
                          "etc/lynx/wifi-runtime.sh",
                          "usr/libexec/lynx/autonomous-health-start.sh",
                          "usr/share/lynx/health-inputs.sha256",
                          "usr/share/lynx/health-inputs.tar.gz"])
        self.assertEqual(read_boot_v4(self.image)["kernel"],
                         read_boot_v4(self.parent)["kernel"])

    def test_all_active_failure_paths_keep_rescue(self):
        init = self.primary["init"]["data"]
        self.assertIn(b"V55_HEALTH_READY", init)
        self.assertIn(b"/run/lynx/restore-hold", init)
        self.assertNotIn(b"v40_outer_timer", init)
        for entries in (self.primary, self.supplement):
            for name, entry in entries.items():
                if name in ("init", "bin/boot-proof-reboot") or name.startswith("etc/lynx/"):
                    with self.subTest(name=name):
                        self.assertNotIn(b"poweroff -f", entry["data"])
                        self.assertNotIn(b"/bin/boot-proof-reboot", entry["data"])
        self.assertIn(b"exit 1", self.primary["bin/boot-proof-reboot"]["data"])
        health_start = self.supplement["usr/libexec/lynx/autonomous-health-start.sh"]["data"]
        self.assertNotIn(b"STARTUP_TIMEOUT_POWER_OFF", health_start)
        self.assertNotIn(b"poweroff -f", health_start)
        self.assertIn(b"install_script guard-policy-v55.sh\ninstall_script thermal-watch.sh", health_start)
        archive = self.supplement["usr/share/lynx/health-inputs.tar.gz"]["data"]
        self.assertEqual(v55.sha(archive).encode() + b"\n",
                         self.supplement["usr/share/lynx/health-inputs.sha256"]["data"])
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            manifest = json.load(tar.extractfile("manifest.json"))
            for name, entry in manifest["files"].items():
                data = tar.extractfile(name).read()
                self.assertEqual(entry,
                                 {"bytes": len(data), "sha256": v55.sha(data)}, name)
            for name in ("scripts/battery-watch.sh", "scripts/thermal-watch.sh",
                         "scripts/thermal-cooling-watch.sh",
                         "scripts/lynx-health-supervisor.sh",
                         "review/cpu-temperature-guard.sh", "scripts/guard-policy-v55.sh"):
                data = tar.extractfile(name).read()
                with self.subTest(nested=name):
                    self.assertNotIn(b"poweroff -f", data)
                    self.assertEqual(manifest["files"][name],
                                     {"bytes": len(data), "sha256": v55.sha(data)})
                    self.assertEqual(subprocess.run(["sh", "-n"], input=data).returncode, 0)
            self.assertIn(b"check_once || true",
                          tar.extractfile("scripts/thermal-watch.sh").read())
            battery_watch = tar.extractfile("scripts/battery-watch.sh").read()
            self.assertIn(b"STOP_MILLIDEGREES=$guard_battery_stop\n", battery_watch)
            self.assertNotIn(b"STOP_MILLIDEGREES=45000\n", battery_watch)
            self.assertIn(b"STOP_MILLIDEGREES=$guard_thermal_stop\n",
                          tar.extractfile("scripts/thermal-watch.sh").read())
            cooling = tar.extractfile("scripts/thermal-cooling-watch.sh").read()
            for term in (b'-ge "$guard_thermal_stop"', b'-le "$guard_cooling_release"', b'"$initial" -lt 65000'):
                self.assertIn(term, cooling)
            self.assertIn(b'[ "$value" -lt 65000 ]',
                          tar.extractfile("review/cpu-temperature-guard.sh").read())
            self.assertNotIn(b'50C is a conservative test cutoff',
                             tar.extractfile("review/cpu-temperature-guard.sh").read())
            self.assertNotIn(b'Existing temperature shutdown watchers', cooling)
            supervisor = tar.extractfile("scripts/lynx-health-supervisor.sh").read()
            self.assertIn(b'[ "$battery" -lt "$guard_battery_stop" ]', supervisor)
            self.assertNotIn(b'[ "$battery" -lt 45000 ]', supervisor)
            self.assertIn(b'[ "$value" -lt "$guard_thermal_ceiling" ]', supervisor)
            self.assertIn(b'[ "$maximum" -ge "$guard_thermal_stop" ]', supervisor)
            self.assertIn(b"LYNX_HEALTH_QUIESCENT_RESCUE_ACTIVE",
                          tar.extractfile("scripts/lynx-health-supervisor.sh").read())

    def test_broad_shutdown_scan(self):
        allowed = b"log 'V55_NO_OUTER_SHUTDOWN_TIMER; RESCUE_REMAINS_ACTIVE'\n"
        v55.broad_scan_members("test", {"ok.sh": allowed})
        for bad in (b'    "$BB" poweroff\n',
                    b'    "$BB" reboot\n',
                    b'    "$BB" halt\n',
                    b'    echo b > /proc/sysrq-trigger\n',
                    b'    fd=$(exec 3< /dev/watchdog)\n'):
            with self.subTest(bad=bad[:40]):
                with self.assertRaises(ValueError):
                    v55.broad_scan_members("test", {"bad.sh": bad})

    def test_warm_start_waits_in_rescue_without_restarting_bootstrap(self):
        start = self.supplement["usr/libexec/lynx/autonomous-health-start.sh"]["data"]
        parent = self.supplement["etc/lynx/autonomous-health-local-handoff.sh"]["data"]
        for term in (b"wait_cpu_temperature_guard", b"wait_once_stable",
                     b'[ "$temp" -lt 45000 ] || return 1',
                     b'[ "$value" -lt 60000 ] || hot=1',
                     b"if cooling_temperature_ready; then",
                     b'[ "$ok" -ge 5 ] && break',
                     b'[ "$batt_ok" -ge 5 ] && break',
                     b'[ "$cool_ok" -ge 5 ] && break',
                     b'if [ "$invalid" -le 30 ]; then "$BB" sleep 1; else "$BB" sleep 10; fi',
                     b'if [ "$batt_invalid" -le 30 ]; then "$BB" sleep 1; else "$BB" sleep 10; fi',
                     b'if [ "$cool_invalid" -le 30 ]; then "$BB" sleep 1; else "$BB" sleep 10; fi',
                     b"BATTERY_RESERVE_WAIT",
                     b"BATTERY_STARTUP_RETRY",
                     b"COOLING_TEMPERATURE_RETRY",
                     b"CPU_TEMPERATURE_GUARD_RETRY",
                     b"ONCE_CHECK_RETRY",
                     b"thermal_wait_heartbeat",
                     b'"$temp" -le 125000'):
            self.assertIn(term, start)
        self.assertNotIn(b'while [ "$temp" -ge 35000 ]', start)
        self.assertNotIn(b'[ "$value" -lt 40000 ] || hot=1', start)
        self.assertNotIn(b"cooling temperature deadline exceeded", start)
        self.assertNotIn(b'[ "$invalid" -lt 30 ] || fail', start)
        self.assertNotIn(b'rm -f "$RUN/health-bootstrap/thermal-wait"', start)
        self.assertNotIn(b"cooling watcher did not become ready", start)
        self.assertIn(b"wait_cooling_temperature_ready", start)
        self.assertIn(b"local_started=$local_now", parent)
        self.assertIn(b"local_now-local_wait", parent)
        self.assertIn(b"LOCAL_HEALTH_BOOT_CHILD_DEADLINE; BUSYBOX_RESCUE_ACTIVE", parent)
        self.assertIn(b"LOCAL_HEALTH_SUPERVISOR_RETRY", parent)
        self.assertIn(b'[ "$local_ok" -ge 5 ] && break', parent)
        self.assertIn(b'if [ "$local_invalid" -le 30 ]; then $BB sleep 1; else $BB sleep 10; fi', parent)
        self.assertIn(b'> /run/lynx/local-supervisor-once.log 2>&1 </dev/null', parent)
        self.assertNotIn(b'[ "$local_invalid" -lt 30 ] || return 1', parent)

    def test_local_handoff_supervisor_once_survives_closed_stdio_fds(self):
        # PID 1 has no fd 0, 1, or 2 before init's exec redirection.
        # Verify the extracted final supervisor loop in V55w succeeds with
        # fd 0/1/2 closed, and that V55v's unredirected loop fails on closed fd 1.
        def extract_final_loop(image_bytes: bytes) -> str:
            primary = read_newc(decompress(read_boot_v4(image_bytes)["ramdisk"]))
            n = int(primary["etc/lynx/payload-bytes"]["data"].strip())
            supp = read_newc(gzip.decompress(image_bytes[self.offset:self.offset + n]))
            text = supp["etc/lynx/autonomous-health-local-handoff.sh"]["data"].decode()
            marker = "    local_ok=0 local_invalid=0\n"
            self.assertIn(marker, text)
            tail = marker + text.split(marker, 1)[1]
            return tail.split("    log 'LOCAL_HEALTH_BOOT_READY", 1)[0]

        def run_closed_fds(loop_src: str, max_calls: int = 10):
            with tempfile.TemporaryDirectory() as scratch:
                root = Path(scratch)
                log_out = root / "local-supervisor-once.log"
                cnt = root / "cnt"
                cnt.write_text("0\n")
                mock_sup = root / "lynx-health-supervisor.sh"
                mock_sup.write_text(
                    "#!/bin/sh\n"
                    f"n=$(cat {cnt}); n=$((n+1)); echo $n > {cnt}\n"
                    f"[ \"$n\" -le {max_calls} ] || exit 99\n"
                    "echo 'LYNX_HEALTH_OK mock=1'\n"
                )
                mock_sup.chmod(0o755)
                fake_bb = root / "fake-bb"
                fake_bb.write_text(
                    "#!/bin/sh\n"
                    "case \"$1\" in\n"
                    "  sleep) exit 0;;\n"
                    "  sh) shift; exec sh \"$@\";;\n"
                    "  *) exec \"$@\";;\n"
                    "esac\n"
                )
                fake_bb.chmod(0o755)
                patched = (
                    loop_src
                    .replace("/run/lynx/lynx-health-supervisor.sh", str(mock_sup))
                    .replace("/run/lynx/local-supervisor-once.log", str(log_out))
                )
                driver = (
                    f"BB={fake_bb}\n"
                    f"log() {{ printf '%s\\n' \"$*\" >> {root}/boot.log; }}\n"
                    "exec 0>&- 1>&- 2>&-\n"
                    + patched
                    + f"\n[ \"$local_ok\" -ge 5 ] && printf 'DONE\\n' > {root}/done\n"
                )
                # Terminate if unredirected loop loops until max_calls
                res = subprocess.run(["sh", "-c", driver], capture_output=True, text=True, timeout=5)
                done = (root / "done").exists()
                sup_log = log_out.read_text() if log_out.exists() else ""
                return res.returncode, done, int(cnt.read_text().strip()), sup_log

        rc, done, calls, sup_log = run_closed_fds(extract_final_loop(self.image))
        self.assertEqual(rc, 0)
        self.assertTrue(done)
        self.assertEqual(calls, 5)
        self.assertIn("LYNX_HEALTH_OK mock=1", sup_log)

        # Regression: V55v (7d01b6de) fails on closed fd 1 (never reaches DONE).
        v55v_path = v55.PORT / "artifacts/principle10-v55v-offline/nord3-principle10-v55v-untested.img"
        if not v55v_path.exists():
            v55v_path = v55.ROOT / "backups/v55v-image-20261206/nord3-principle10-v55v-7d01b6de.img"
        v55v_bytes = v55v_path.read_bytes()
        self.assertTrue(v55.sha(v55v_bytes).startswith("7d01b6de"))
        v55v_loop = extract_final_loop(v55v_bytes)
        self.assertNotIn("local-supervisor-once.log", v55v_loop)
        # Bound the endless retry loop at 6 iterations for the regression check.
        bounded = v55v_loop.replace("while :; do", "iter=0; while [ \"$iter\" -lt 6 ]; do iter=$((iter+1));")
        _, done_v, calls_v, _ = run_closed_fds(bounded, max_calls=20)
        self.assertFalse(done_v)
        self.assertEqual(calls_v, 6)

    def test_stability_and_glitch_tolerance_loops(self):
        start = self.supplement["usr/libexec/lynx/autonomous-health-start.sh"]["data"].decode()
        # Extract helper definitions (say/fail/thermal_wait_heartbeat/wait_cpu_temperature_guard/wait_once_stable)
        # up to the first `case "${1:-}" in` so we execute the exact shipped shell functions.
        helpers = start.split('case "${1:-}" in', 1)[0]
        self.assertIn("wait_cpu_temperature_guard()", helpers)
        self.assertIn("wait_once_stable()", helpers)
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "health-bootstrap").mkdir()
            sleep_log = root / "sleeps"
            fake_bb = root / "fake-bb"
            fake_bb.write_text(
                "#!/bin/sh\n"
                "case \"$1\" in\n"
                f"  sleep) echo \"$2\" >> {sleep_log}; exit 0;;\n"
                "  mv) shift; exec mv \"$@\";;\n"
                "  rm) shift; exec rm \"$@\";;\n"
                "  sh) shift; exec sh \"$@\";;\n"
                "  *) exec \"$@\";;\n"
                "esac\n"
            )
            fake_bb.chmod(0o755)

            def run_guard_seq(seq: list[int]):
                sleep_log.write_text("")
                seq_file = root / "seq"
                seq_file.write_text("\n".join(str(x) for x in seq) + "\n")
                cnt_file = root / "cnt"
                cnt_file.write_text("0\n")
                driver = (
                    helpers
                    + f"\nBB={fake_bb}\nRUN={root}\n"
                    + f"lynx_cpu_temperature_guard() {{\n"
                    + f"  n=$(cat {cnt_file}); n=$((n+1)); echo $n > {cnt_file}\n"
                    + f"  rc=$(sed -n \"${{n}}p\" {seq_file})\n"
                    + f"  [ -n \"$rc\" ] || return 2\n"
                    + f"  return \"$rc\"\n"
                    + f"}}\n"
                    + "wait_cpu_temperature_guard\n"
                )
                res = subprocess.run(["sh", "-c", driver], capture_output=True, text=True)
                sleeps = sleep_log.read_text().split()
                return res, int(cnt_file.read_text().strip()), sleeps

            # 4 valid + 1 invalid glitch + 5 valid -> must take all 10 calls and pass
            res, calls, _ = run_guard_seq([0, 0, 0, 0, 2, 0, 0, 0, 0, 0])
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertEqual(calls, 10)
            # 2 valid + 1 hot + 5 valid -> must reset on hot and pass after 8 calls
            res, calls, _ = run_guard_seq([0, 0, 1, 0, 0, 0, 0, 0])
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertEqual(calls, 8)
            self.assertIn("CPU_TEMPERATURE_GUARD_WAIT", res.stdout)
            # 35 invalid in a row + 5 valid -> never terminal; backs off 1s (first 30) -> 10s (31..35)
            res, calls, sleeps = run_guard_seq([2] * 35 + [0] * 5)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertEqual(calls, 40)
            self.assertEqual(sleeps[:30], ["1"] * 30)
            self.assertEqual(sleeps[30:35], ["10"] * 5)

            # Same check for wait_once_stable
            def run_once_seq(seq: list[int]):
                sleep_log.write_text("")
                seq_file = root / "oseq"
                seq_file.write_text("\n".join(str(x) for x in seq) + "\n")
                cnt_file = root / "ocnt"
                cnt_file.write_text("0\n")
                mock_script = root / "mock-once.sh"
                mock_script.write_text(
                    "#!/bin/sh\n"
                    f"n=$(cat {cnt_file}); n=$((n+1)); echo $n > {cnt_file}\n"
                    f"rc=$(sed -n \"${{n}}p\" {seq_file})\n"
                    "exit ${rc:-1}\n"
                )
                mock_script.chmod(0o755)
                driver = (
                    helpers
                    + f"\nBB={fake_bb}\nRUN={root}\n"
                    + f"wait_once_stable 'mock once refused' '{mock_script}'\n"
                )
                res = subprocess.run(["sh", "-c", driver], capture_output=True, text=True)
                sleeps = sleep_log.read_text().split()
                return res, int(cnt_file.read_text().strip()), sleeps

            res, calls, sleeps = run_once_seq([1] * 35 + [0] * 5)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertEqual(calls, 40)
            self.assertEqual(sleeps[:30], ["1"] * 30)
            self.assertEqual(sleeps[30:35], ["10"] * 5)

    def test_cpu_guard_waits_only_for_valid_heat(self):
        archive = self.supplement["usr/share/lynx/health-inputs.tar.gz"]["data"]
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            guard = tar.extractfile("review/cpu-temperature-guard.sh").read()
        with tempfile.TemporaryDirectory() as root:
            zones = [("soc_max", "38000"), ("cpu_0", "39000"),
                     ("cpu_1", "40000")]
            for index, (kind, value) in enumerate(zones):
                zone = Path(root) / f"thermal_zone{index}"
                zone.mkdir()
                (zone / "type").write_text(kind + "\n")
                (zone / "temp").write_text(value + "\n")
            script = guard.replace(b"/sys/class/thermal/thermal_zone*",
                                   str(Path(root) / "thermal_zone*").encode())
            def result():
                return subprocess.run(["sh", "-c", script.decode() +
                                       "\nlynx_cpu_temperature_guard"],
                                      capture_output=True).returncode
            self.assertEqual(result(), 0)
            (Path(root) / "thermal_zone1/temp").write_text("66000\n")
            self.assertEqual(result(), 1)
            (Path(root) / "thermal_zone2/temp").write_text("invalid\n")
            self.assertEqual(result(), 2)
            (Path(root) / "thermal_zone2/temp").unlink()
            self.assertEqual(result(), 2)

    def test_ram_policy_defaults_root_override_and_invalid_config(self):
        archive = self.supplement["usr/share/lynx/health-inputs.tar.gz"]["data"]
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            policy = tar.extractfile("scripts/guard-policy-v55.sh").read()
            cooling = tar.extractfile("scripts/thermal-cooling-watch.sh").read()
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch) / "root"
            etc = root / "etc/lynx"
            etc.mkdir(parents=True)
            policy = policy.replace(b"policy_root=/run/lynx/persistent-alpine",
                                    ("policy_root=" + str(root)).encode())
            policy_path = Path(scratch) / "policy.sh"
            policy_path.write_bytes(policy)
            def read_policy():
                script = (f'. {policy_path}\nlynx_guard_policy; status=$?\n'
                          'printf "%s %s %s %s %s\\n" "$status" "$guard_battery_stop" '
                          '"$guard_thermal_stop" "$guard_thermal_ceiling" '
                          '"$guard_cooling_release"\n')
                return subprocess.run(["sh", "-c", script], capture_output=True, text=True,
                                      env={**os.environ, "LYNX_GUARD_POLICY_MARKER": ""})
            self.assertEqual(read_policy().stdout.strip(), "0 60000 65000 75000 60000")
            (root / "etc/alpine-release").write_text("3.24.2\n")
            config = etc / "guards.conf"
            config.write_text("BATTERY_STOP_MILLIDEG=55000\n"
                              "THERMAL_STOP_MILLIDEG=64000\n"
                              "THERMAL_HARD_CEILING_MILLIDEG=74000\n"
                              "COOLING_RELEASE_MILLIDEG=58000\n"
                              "BATTERY_LOW_PERCENT=5\nREADS_TO_ACT=10\n")
            self.assertEqual(read_policy().stdout.strip(), "0 55000 64000 74000 58000")
            cooling = cooling.replace(b". /run/lynx/guard-policy-v55.sh",
                                      (". " + str(policy_path)).encode())
            cooling_path = Path(scratch) / "cooling.sh"
            cooling_path.write_bytes(cooling)
            def decide(value):
                return subprocess.run(["sh", str(cooling_path), "--decide", "0", str(value)],
                                      capture_output=True, text=True,
                                      env={**os.environ, "LYNX_GUARD_POLICY_MARKER": ""})
            self.assertEqual(decide(63000).stdout.strip(), "0")
            self.assertEqual(decide(64000).stdout.strip(), "1")
            config.write_text(config.read_text().replace("64000", "$(touch /tmp/unsafe)"))
            self.assertEqual(read_policy().stdout.strip(), "1 60000 65000 75000 60000")
            self.assertEqual(decide(40000).stdout.strip(), "0")
            self.assertEqual(decide(66000).stdout.strip(), "1")
            config.write_text("BATTERY_STOP_MILLIDEG=60000\n")
            self.assertEqual(read_policy().stdout.strip(), "1 60000 65000 75000 60000")
            self.assertEqual(decide(66000).stdout.strip(), "1")

    def test_functional_handoff_and_shell_syntax(self):
        handoff = self.supplement["etc/lynx/persistent-openrc-handoff.sh"]["data"]
        self.assertEqual(handoff, (v55.PORT / "persistent-openrc-handoff-v55.sh").read_bytes())
        for term in (b"/sbin/openrc-init", b"/lib/ld-musl-aarch64.so.1",
                     b"/etc/init.d/lynx-health", b"sh -n", b"/sbin/openrc --version",
                     b"/usr/bin/python3 --version", b"default/lynx-health"):
            self.assertIn(term, handoff)
        self.assertNotIn(b"sha256sum", handoff)
        scripts = [self.primary["init"]["data"],
                   self.primary["bin/boot-proof-reboot"]["data"],
                   self.supplement["etc/lynx/openrc-handoff-guard.sh"]["data"],
                   self.supplement["etc/lynx/wifi-runtime.sh"]["data"],
                   self.supplement["etc/lynx/autonomous-health-local-handoff.sh"]["data"],
                   self.supplement["usr/libexec/lynx/autonomous-health-start.sh"]["data"],
                   handoff]
        for script in scripts:
            with self.subTest(script=v55.sha(script)[:12]):
                result = subprocess.run(["sh", "-n"], input=script, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr.decode())

    def _run_extracted_handoff_guard(self, image_bytes: bytes, *,
                                     battery_temp_mc: int, thermal_max_mc: int,
                                     battery_capacity: int = 50):
        primary = read_newc(decompress(read_boot_v4(image_bytes)["ramdisk"]))
        n = int(primary["etc/lynx/payload-bytes"]["data"].strip())
        supplement = read_newc(gzip.decompress(image_bytes[self.offset:self.offset + n]))
        guard = supplement["etc/lynx/openrc-handoff-guard.sh"]["data"]
        archive = supplement["usr/share/lynx/health-inputs.tar.gz"]["data"]
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            run_dir = root / "run"
            sys_dir = root / "sys"
            proc_dir = root / "proc"
            etc_dir = root / "etc"
            for d in (run_dir / "health-bootstrap", run_dir / "thermal-cooling-watch",
                      sys_dir / "module/lynx_battery_monitor",
                      sys_dir / "bus/i2c/devices/7-0055",
                      sys_dir / "class/thermal", proc_dir, etc_dir):
                d.mkdir(parents=True)
            with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
                for script_name in ("thermal-watch.sh", "battery-watch.sh",
                                    "thermal-cooling-watch.sh"):
                    dest = run_dir / script_name
                    dest.write_bytes(tar.extractfile(f"scripts/{script_name}").read())
                    dest.chmod(0o700)
            token = "test-boot-token-v55s\n"
            (etc_dir / "session-token").write_text(token)
            (run_dir / "local-boot-ready").write_text(token)
            (run_dir / "bootstrap-result").write_text("0\n")
            (run_dir / "health-bootstrap/ready").write_text("ok\n")
            (run_dir / "ssh-ready").write_text("ok\n")
            (run_dir / "thermal-watch.ready").write_text("ok\n")
            (run_dir / "thermal-cooling-watch/ready").write_text("ok\n")
            (sys_dir / "bus/i2c/devices/7-0055/battery_snapshot").write_text("ok\n")
            (proc_dir / "uptime").write_text("120.50 100.00\n")
            (run_dir / "battery-last").write_text(
                "sample_uptime_seconds=115\n"
                "gauge_device_type=42495\n"
                f"temperature_millidegrees_celsius={battery_temp_mc}\n"
                "temperature_error=0\n"
                "voltage_error=0\n"
                "current_error=0\n"
                "capacity_error=0\n"
                f"capacity_percent={battery_capacity}\n"
            )
            cool_base = min(30000, thermal_max_mc)
            for idx, (kind, val) in enumerate([
                ("soc_max", cool_base),
                ("cpu_0", cool_base),
                ("cpu_1", thermal_max_mc),
            ]):
                zone = sys_dir / f"class/thermal/thermal_zone{idx}"
                zone.mkdir()
                (zone / "type").write_text(kind + "\n")
                (zone / "temp").write_text(f"{val}\n")
            for idx in range(3):
                dev = sys_dir / f"class/thermal/cooling_device{idx}"
                dev.mkdir()
                (dev / "type").write_text(f"thermal-cpufreq-{idx}\n")
                (dev / "cur_state").write_text("0\n")

            patched_guard = guard
            for old, new in (
                (b"\nRUN=/run/lynx\n", f"\nRUN={run_dir}\n".encode()),
                (b"\nSYS=/sys\n", f"\nSYS={sys_dir}\n".encode()),
                (b"\nPROC=/proc\n", f"\nPROC={proc_dir}\n".encode()),
                (b"\nETC=/etc/lynx\n", f"\nETC={etc_dir}\n".encode()),
            ):
                self.assertIn(old, patched_guard)
                patched_guard = patched_guard.replace(old, new, 1)
            guard_path = root / "openrc-handoff-guard.sh"
            guard_path.write_bytes(patched_guard)
            guard_path.chmod(0o700)

            procs = []
            try:
                for pidfile, expected_arg in (
                    (run_dir / "thermal-watch.pid", "/run/lynx/thermal-watch.sh"),
                    (run_dir / "battery-watch.pid", "/run/lynx/battery-watch.sh"),
                    (run_dir / "thermal-cooling-watch/pid", "/run/lynx/thermal-cooling-watch.sh"),
                ):
                    p = subprocess.Popen(["sleep", "60"])
                    procs.append(p)
                    pidfile.write_text(f"{p.pid}\n")
                    pdir = proc_dir / str(p.pid)
                    pdir.mkdir()
                    (pdir / "cmdline").write_bytes(
                        b"/bin/busybox\x00sh\x00" + expected_arg.encode() + b"\x00"
                    )
                env = {**os.environ, "LYNX_OPENRC_AUTHORITY": "local"}
                return subprocess.run(
                    ["sh", str(guard_path), "--check"],
                    capture_output=True, text=True, env=env,
                )
            finally:
                for p in procs:
                    p.terminate()
                for p in procs:
                    p.wait(timeout=5)

    def test_extracted_handoff_guard_execution_and_boundaries(self):
        v55.verify_handoff_guard_pins(
            self.supplement["etc/lynx/openrc-handoff-guard.sh"]["data"],
            self.supplement["usr/share/lynx/health-inputs.tar.gz"]["data"],
        )
        ok = self._run_extracted_handoff_guard(
            self.image, battery_temp_mc=44900, thermal_max_mc=59900
        )
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn(
            "OPENRC_HANDOFF_GUARD_PASS battery_millidegrees=44900 "
            "thermal_max_millidegrees=59900 cooling_controls=3",
            ok.stdout,
        )
        hot_batt = self._run_extracted_handoff_guard(
            self.image, battery_temp_mc=45000, thermal_max_mc=59900
        )
        self.assertNotEqual(hot_batt.returncode, 0)
        self.assertIn("battery temperature is not below 45C", hot_batt.stderr)
        hot_cpu = self._run_extracted_handoff_guard(
            self.image, battery_temp_mc=44900, thermal_max_mc=60000
        )
        self.assertNotEqual(hot_cpu.returncode, 0)
        self.assertIn("CPU/SoC temperatures must all be below 60C", hot_cpu.stderr)

        # Regression test: the defective V55r (1cdb22ef) image must fail both
        # the pin self-check and live execution of its own extracted guard.
        v55r_path = v55.PORT / "artifacts/principle10-v55r-offline/nord3-principle10-v55r-untested.img"
        if not v55r_path.exists():
            v55r_path = v55.ROOT / "backups/v55r-image-20261205/nord3-principle10-v55r-1cdb22ef.img"
        v55r_bytes = v55r_path.read_bytes()
        self.assertTrue(v55.sha(v55r_bytes).startswith("1cdb22ef"))
        v55r_primary = read_newc(decompress(read_boot_v4(v55r_bytes)["ramdisk"]))
        v55r_n = int(v55r_primary["etc/lynx/payload-bytes"]["data"].strip())
        v55r_supp = read_newc(gzip.decompress(v55r_bytes[self.offset:self.offset + v55r_n]))
        with self.assertRaises(ValueError):
            v55.verify_handoff_guard_pins(
                v55r_supp["etc/lynx/openrc-handoff-guard.sh"]["data"],
                v55r_supp["usr/share/lynx/health-inputs.tar.gz"]["data"],
            )
        bad = self._run_extracted_handoff_guard(
            v55r_bytes, battery_temp_mc=30000, thermal_max_mc=35000
        )
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("watcher source hash differs", bad.stderr)

    def test_builder_refuses_unexpected_parent(self):
        original = self.parent
        primary = read_newc(decompress(read_boot_v4(original)["ramdisk"]))
        with self.assertRaises((ValueError, AssertionError)):
            v55.patch_init(primary["init"]["data"].replace(
                b"V41_OUTER_DEADLINE_POWER_OFF", b"SOMETHING_CHANGED"))


if __name__ == "__main__":
    unittest.main()
