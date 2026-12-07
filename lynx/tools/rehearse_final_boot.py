#!/usr/bin/env python3
"""Offline rehearsal of a V55-family boot image: its own scripts, in order, in a sandbox with a fake phone.

Runs the image's real autonomous-health-local-handoff.sh, autonomous-health-start.sh, all watchers, the
rest of its init from the health start on, openrc-handoff-guard.sh and persistent-openrc-handoff.sh at their real paths,
until they would exec Alpine's openrc-init. Never contacts Lynx.

Simulated (so NOT proven here): the kernel and its modules, sensors, cpuidle and cooling controls, the
hardware preflight (skipped), the disk, mount and chroot, and nohup. Nexus's busybox runs it, not Lynx's. `[ -b /dev/sdc85 ]` becomes `[ -e ... ]`.
Everything in init before the health start (Wi-Fi, SSH, bootstrap) is not run.

Usage: rehearse_final_boot.py IMAGE [--battery MC] [--soc MC] [--event S:SENSOR:VALUE ...] [--timeout S]
An event changes a reading S seconds after the start: SENSOR is battery or soc (VALUE in millidegrees, or
"bad" for an unreadable sample) or capacity (VALUE in percent). Example, a 2 s battery glitch: --event 0:battery:bad --event 2:battery:34000
Prints one JSON line; exit 0 only if the handover was reached.
"""
import argparse
import gzip
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_v55_principle10_boot as v55  # noqa: E402

HEALTH = b". /etc/lynx/autonomous-health-local-handoff.sh || stop\n"   # init from here to its end is run
MARK = b"log 'V55_HEALTH_READY; RETRYING_OPENRC_HANDOFF_NO_POWEROFF'\n"
GUARDS = ("THERMAL_STOP_MILLIDEG=65000\nTHERMAL_HARD_CEILING_MILLIDEG=75000\nBATTERY_LOW_PERCENT=5\n"
          "BATTERY_STOP_MILLIDEG=60000\nREADS_TO_ACT=10\n")
# /bin/busybox: the real one, except for what would need the phone's kernel or disk.
WRAPPER = r"""#!/bin/busybox.real sh
case "$1" in
insmod) [ -s "$2" ] || { echo "insmod: missing $2" >&2; exit 1; }; n=${2##*/}; n=$(echo "${n%.ko}" | /bin/busybox.real tr - _); /bin/busybox.real mkdir -p /sys/module/$n; exit 0;;
rmmod) exec /bin/busybox.real rmdir /sys/module/$2;;
sh) case "$2" in */autonomous-health-preflight.sh) echo REHEARSAL_PREFLIGHT_SKIPPED; exit 0;; esac;;
blkid) echo '/dev/sdc85: LABEL="LYNXROOT" UUID="13dc3665-b062-405e-b674-ceae8972fc0f" TYPE="ext4"'; exit 0;;
mount) case "$*" in *ext4*) /bin/busybox.real cp -a /fakeroot/. /run/lynx/persistent-alpine/;; esac; exit 0;;
umount) exit 0;;
nohup) shift; trap '' HUP; exec "$@";;   # Ubuntu's busybox has none
chroot) case "$3" in /sbin/openrc-init) echo reached > /run/lynx/REHEARSAL_HANDOVER;; esac; exit 0;;
esac
exec /bin/busybox.real "$@"
"""


def put(path: Path, data, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode())
    path.chmod(mode)


def members(image: bytes):
    offset = json.loads((v55.PORT / "known-good-v19/recipe.json").read_text())["payload_offset"]
    primary = v55.read_newc(v55.decompress(v55.read_boot_v4(image)["ramdisk"]))
    size = int(primary["etc/lynx/payload-bytes"]["data"].strip())
    return primary, v55.read_newc(gzip.decompress(image[offset:offset + size]))


def battery(mc, capacity=85) -> str:
    bad = mc == "bad"
    return (f"gauge_device_type=42495\ntemperature_millidegrees_celsius={0 if bad else mc}\ntemperature_error={int(bad)}\nvoltage_error=0\n"
            f"current_error=0\ncapacity_error=0\ngauge_current_ma_signed=300\ncapacity_percent={capacity}\n")


def swap(path: Path, text: str) -> None:
    """Replace in one step: a half-written file would be a glitch we did not ask for."""
    tmp = path.with_name(path.name + ".new")
    tmp.write_text(text)
    tmp.replace(path)


def set_sensor(root: Path, sensor: str, value) -> None:
    if sensor == "capacity":   # percent, at a normal 34 C
        swap(root / "sys/bus/i2c/devices/7-0055/battery_snapshot", battery(34000, value))
    elif sensor == "battery":
        swap(root / "sys/bus/i2c/devices/7-0055/battery_snapshot", battery(value))
    else:
        for zone in (root / "sys/class/thermal").glob("thermal_zone*"):
            swap(zone / "temp", f"{value}\n")


def build_root(root: Path, image: bytes, batt: int, soc: int) -> None:
    primary, supplement = members(image)
    for name, entry in supplement.items():
        if name.startswith(("etc/lynx/", "usr/libexec/lynx/", "usr/share/lynx/")) and entry["data"]:
            put(root / name, entry["data"], 0o755)
    busybox = shutil.which("busybox")
    put(root / "bin/busybox.real", Path(busybox).read_bytes(), 0o755)
    put(root / "bin/busybox", WRAPPER, 0o755)
    for applet in subprocess.run([busybox, "--list"], capture_output=True, text=True, check=True).stdout.split():
        if applet not in ("busybox", "poweroff", "reboot", "halt"):
            (root / "bin" / applet).symlink_to("busybox.real")
    token = "rehearsal-token\n"
    put(root / "etc/lynx/session-token", token)
    for name, text in (("local-boot-ready", token), ("bootstrap-result", "0\n"), ("ssh-ready", "ok\n")):
        put(root / "run/lynx" / name, text)
    s = root / "sys"
    for i, kind in enumerate(("soc_max", "cpu_little", "cpu_big")):
        put(s / f"class/thermal/thermal_zone{i}/type", kind + "\n")
        put(s / f"class/thermal/thermal_zone{i}/temp", f"{soc}\n")
    for i in range(3):
        for name, text in (("type", f"thermal-cpufreq-{i}\n"), ("cur_state", "0\n"), ("max_state", "5\n")):
            put(s / f"class/thermal/cooling_device{i}/{name}", text)
    for i in range(2):
        for st, n in ((0, "WFI"), (1, "deep")):
            put(s / f"devices/system/cpu/cpu{i}/cpuidle/state{st}/name", n + "\n")
            put(s / f"devices/system/cpu/cpu{i}/cpuidle/state{st}/disable", "0\n")
    put(s / "bus/i2c/devices/7-0055/raw_device_type", "42495\n")
    put(s / "bus/i2c/devices/7-0055/battery_snapshot", battery(batt))
    put(s / "class/block/sdc85/uevent", "PARTNAME=userdata\n")
    put(s / "class/block/sdc85/size", "466026432\n")
    (s / "module").mkdir()
    fake = root / "fakeroot"
    put(fake / "etc/alpine-release", "3.24.2\n")
    put(fake / "etc/lynx/guards.conf", GUARDS)
    for name in ("sbin/openrc-init", "sbin/openrc", "lib/ld-musl-aarch64.so.1", "etc/init.d/lynx-health"):
        put(fake / name, "#!/bin/sh\n", 0o755)
    (fake / "etc/runlevels/default").mkdir(parents=True)
    (fake / "etc/runlevels/default/lynx-health").symlink_to("../../init.d/lynx-health")
    for d in ("dev", "proc", "sys", "run"):
        (fake / d).mkdir()
    handoff = root / "etc/lynx/persistent-openrc-handoff.sh"
    handoff.write_bytes(v55.replace_once(handoff.read_bytes(), b"[ -b /dev/sdc85 ]", b"[ -e /dev/sdc85 ]"))
    init = primary["init"]["data"]
    v55.require(init.count(MARK) == 1, "this image has no V55 retry loop in its init")
    v55.require(init.count(HEALTH) == 1, "cannot find the health start in this image's init")
    # The kernel starts Lynx's PID 1 without fd 0, 1 and 2 (seen on the phone, 2026-12-07): anything that prints
    # without a redirection fails. V55v never left rescue because of it, and passed here while we gave it a stdout.
    put(root / "rehearse.sh", b"""exec <&- >&- 2>&-
BB=/bin/busybox
log() { echo "$*" >> /run/lynx/boot.log; }
stop() { log REHEARSAL_STOP; exit 1; }
lynx_bootdiag_append() { log "BOOTDIAG $*"; }
""" + HEALTH + init.split(HEALTH, 1)[1], 0o755)
    put(root / "kmsg", "")
    put(root / "sdc85", "")
    for d in ("proc", "dev", "tmp"):
        (root / d).mkdir(exist_ok=True)


def rehearse(image: bytes, batt=34000, soc=44000, events=(), timeout=150, follow_retries=False) -> dict:
    with tempfile.TemporaryDirectory(prefix="lynx-rehearsal-") as scratch:
        root = Path(scratch)
        build_root(root, image, batt, soc)
        for _, sensor, value in [e for e in events if e[0] <= 0]:
            set_sensor(root, sensor, value)
        events = [e for e in events if e[0] > 0]
        argv = ["bwrap", "--unshare-all", "--die-with-parent", "--bind", str(root), "/", "--proc", "/proc",
                "--dev", "/dev", "--bind", str(root / "kmsg"), "/dev/kmsg", "--bind", str(root / "sdc85"), "/dev/sdc85",
                "--setenv", "PATH", "/bin"]
        if Path("/lib64").exists():   # a dynamically linked busybox needs the host's libraries
            argv += ["--ro-bind", "/usr/lib", "/usr/lib", "--symlink", "usr/lib", "/lib", "--ro-bind", "/lib64", "/lib64"]
        argv += ["/bin/busybox.real", "sh", "/rehearse.sh"]
        started = time.time()
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

        stop = threading.Event()

        def play():
            for at, sensor, value in sorted(events, key=lambda e: e[0]):
                if stop.wait(max(0, started + at - time.time())):
                    return
                set_sensor(root, sensor, value)
        player = threading.Thread(target=play)
        player.start()
        run, done = root / "run/lynx", False
        while time.time() - started < timeout and not done:
            log = (run / "boot.log").read_text() if (run / "boot.log").exists() else ""
            done = (run / "REHEARSAL_HANDOVER").exists() or ("V55_LOCAL_OPENRC_REFUSED" in log and not follow_retries) or proc.poll() is not None
            time.sleep(0.5)
        stop.set()
        player.join()
        proc.kill()
        out = proc.communicate()[0]

        def text(name):
            p = run / name
            return p.read_text(errors="replace") if p.exists() else ""
        health = text("health-bootstrap-child.log")
        return {"handover_reached": (run / "REHEARSAL_HANDOVER").exists(), "seconds": round(time.time() - started, 1),
                "image": v55.sha(image)[:8], "battery": batt, "soc": soc,
                "waits": len(re.findall(r"(?:STARTUP|GUARD|TEMPERATURE)_WAIT", health)),
                "health_ready": "READY_ON_PHONE_MONITORING_ACTIVE" in health,
                "guard": text("openrc-guard-last.log").strip()[-200:], "boot_log": text("boot.log").split("\n")[-6:],
                "health_tail": health.strip().split("\n")[-3:], "stdout": out.strip()[-300:]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image", type=Path)
    ap.add_argument("--battery", type=int, default=34000)
    ap.add_argument("--soc", type=int, default=44000)
    ap.add_argument("--event", action="append", default=[], metavar="S:SENSOR:VALUE")
    ap.add_argument("--timeout", type=float, default=150)
    a = ap.parse_args()
    events = []
    for text in a.event:
        at, sensor, value = text.split(":")
        if sensor not in ("battery", "soc", "capacity"):
            ap.error("SENSOR is battery, soc or capacity")
        events.append((float(at), sensor, value if value == "bad" else int(value)))
    result = rehearse(a.image.read_bytes(), a.battery, a.soc, events, a.timeout)
    print(json.dumps(result))
    return 0 if result["handover_reached"] else 1


if __name__ == "__main__":
    sys.exit(main())
