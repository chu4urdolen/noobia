#!/usr/bin/env python3
"""Lynx Cellular Bringup and Network Configuration Tool.

Autonomous Republic of Noobia - Principle 10: Graceful quiescence.
Brings up CCCI baseband (MediaTek MT6983 MD1) on OnePlus Nord 3 (Lynx),
unlocks SIM, activates cellular PDP context, and configures ccmni0.
"""

from __future__ import annotations

import os
import re
import select
import stat
import subprocess
import sys
import syslog
import time
from pathlib import Path

# Partition mapping for OnePlus Nord 3 ( Dimensity 9000 MT6983 )
BY_NAME_MAP = {
    "para": "/dev/sdc2",
    "proinfo": "/dev/sdc46",
    "md1img": "/dev/sdc23",
    "md1img_a": "/dev/sdc23",
    "md1img_b": "/dev/sdc58",
    "md3img": "/dev/sdc23",
    "nvcfg": "/dev/sdc9",
    "nvdata": "/dev/sdc10",
    "persist": "/dev/sdc18",
    "protect1": "/dev/sdc19",
    "protect2": "/dev/sdc20",
    "nvram": "/dev/sdc48",
    "otp": "/dev/sdc22",
}

VENDOR_MOUNTS = [
    ("/dev/sdc9", "/mnt/vendor/nvcfg"),
    ("/dev/sdc10", "/mnt/vendor/nvdata"),
    ("/dev/sdc18", "/mnt/vendor/persist"),
    ("/dev/sdc19", "/mnt/vendor/protect_f"),
    ("/dev/sdc20", "/mnt/vendor/protect_s"),
]

VENDOR_SYMLINKS = [
    ("/mnt/vendor/nvdata", "/vendor/nvdata"),
    ("/mnt/vendor/nvcfg", "/vendor/nvcfg"),
    ("/mnt/vendor/protect_f", "/vendor/protect_f"),
    ("/mnt/vendor/protect_s", "/vendor/protect_s"),
    ("/mnt/vendor/nvdata/mdota", "/vendor/mdota"),
    ("/mnt/vendor/nvdata/md3", "/vendor/md3"),
]


CCCI_MODULES_DIR = Path("/var/lib/noobia/ccci/modules")
# Exact stock Android vendor_dlkm.img lib/modules/modules.load order (lines 15-20):
CCCI_BASE_MODULES = (
    "ccci_md_clk",
    "ccci_rtc",
    "ccci_fsm_scp",
    "ccci_ccif",
    "ccci_dpmaif",
)
# ccci_dpmaif needs dvfsrc_get_required_opp_peak_bw from mtk_dvfsrc. Stock Android loads mtk-dvfsrc and
# its regulator in the first-stage vendor ramdisk (modules.load lines 42-43), long before vendor_dlkm's
# CCCI modules; on Lynx only the display stack loaded it, ~65 s too late, so dpmaif failed with
# "Unknown symbol" and the modem ran without its downlink (#910). Load them first, at md1:0.
DVFSRC_DIR = Path("/usr/local/lib/lynx-display/modules")
CCCI_PREREQ_MODULES = (
    ("mtk_dvfsrc", "mtk-dvfsrc.ko"),
    ("mtk_dvfsrc_regulator", "mtk-dvfsrc-regulator.ko"),
)
CCCI_BOOT_PATH = Path("/sys/kernel/ccci/boot")
CCCI_DAEMONS = ("ccci_mdinit", "ccci_rpcd")
DISABLE_SWITCH = Path("/etc/lynx/cellular.disable")
CELLULAR_CONF = Path("/etc/lynx/cellular.conf")
# AT+EPDN=1,"ifst",1 never got an answer (#909, #1638) and ttyC0 stayed silent after it, so no tool could
# read the signal. It is now sent only if mobile data does not flow without it, or if this file exists.
EPDN_ALWAYS_SWITCH = Path("/etc/lynx/cellular-epdn.always")
PIN_FAILED_LATCH = Path("/var/lib/noobia/ccci/pin_failed")
INSMOD_TIMEOUT_S = 15.0
CEREG_WAIT_S = 120.0


def load_cellular_conf(conf_path: Path = CELLULAR_CONF) -> dict[str, str]:
    """Read optional private /etc/lynx/cellular.conf (must be 0600, KEY=VALUE).

    Never returns a default PIN or APN. Refuses group/world-readable files.
    """
    if not conf_path.is_file():
        return {}
    try:
        mode = conf_path.stat().st_mode
    except OSError as exc:
        log(f"Warning: cannot stat {conf_path}: {exc}")
        return {}
    if mode & (stat.S_IRWXG | stat.S_IRWXO):
        log(f"Refusing {conf_path}: must be chmod 600 (not group/world readable)")
        return {}
    out: dict[str, str] = {}
    try:
        for raw in conf_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip().upper()
            v = v.strip().strip('"').strip("'")
            if k in ("SIM_PIN", "PIN") and v:
                out["pin"] = v
            elif k == "APN" and v:
                out["apn"] = v
    except OSError as exc:
        log(f"Warning: cannot read {conf_path}: {exc}")
        return {}
    return out


def data_flows(iface: str, run=subprocess.run) -> bool:
    """True if at least one of three pings through iface comes back (about 10 s at most)."""
    try:
        return run(["ping", "-c", "3", "-W", "3", "-I", iface, "1.1.1.1"], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=15, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def notify_interface_up(send_fn, iface: str, switch: Path = EPDN_ALWAYS_SWITCH, flows=data_flows) -> bool:
    """Send the old EPDN notification only when it is needed. Returns True if it was sent."""
    if not switch.exists() and flows(iface):
        log("Mobile data flows; EPDN not sent, so the AT channel stays free for signal readings.")
        return False
    log('Notifying modem interface state UP (AT+EPDN=1,"ifst",1)...')
    log(f"EPDN ifst -> {send_fn('AT+EPDN=1,\"ifst\",1')}")
    return True


def _write_pin_failed_latch(latch_path: Path, reason: str) -> None:
    latch_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = latch_path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(f"pin_failed_at={int(time.time())}\nreason={reason}\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, latch_path)
    finally:
        tmp.unlink(missing_ok=True)


_CPIN_SECRET_RE = re.compile(r'(?i)(AT\+CPIN\s*=\s*)"?[^"\s,;]+"?')
_CGDCONT_SECRET_RE = re.compile(r'(?i)((?:AT\+CGDCONT|AT\+EIAAPN|\+CGDCONT:)\s*=?\s*\d+\s*,\s*"[^"]*"\s*,\s*)"[^"]*"')
_EIF_RE = re.compile(r"\+EIF:\s*(\d+)\s*,\s*\"?ifup\"?", re.IGNORECASE)


def redact_secrets(text: str) -> str:
    """Redact SIM PIN and APN strings from AT commands and echoed modem replies."""
    text = _CPIN_SECRET_RE.sub(r'\1"<redacted>"', text)
    text = _CGDCONT_SECRET_RE.sub(r'\1"<redacted>"', text)
    return text


def parse_eif_interface(lines: list[str], default: str = "ccmni0") -> str:
    """Parse MediaTek '+EIF: <id>, ifup, ...' -> 'ccmni<id % 100>' (default ccmni0)."""
    for line in lines:
        m = _EIF_RE.search(line)
        if m:
            idx = int(m.group(1)) % 100
            if 0 <= idx <= 20:
                return f"ccmni{idx}"
    return default


def log(msg: str) -> None:
    print(f"[cellular-bringup] {msg}", flush=True)


def emit_sense_line(priority: int, event: str, fields: dict[str, str], text: str) -> str:
    """Emit a canonical noobia-sense line to LOG_USER/LOG_NOTICE."""
    ftokens = " ".join(f"{k}={v}" for k, v in fields.items())
    line = f"NOOBIA P{int(priority)} cellular {event} {ftokens} | {text}".strip()
    try:
        syslog.openlog("noobia-sense", 0, syslog.LOG_USER)
        try:
            syslog.syslog(syslog.LOG_NOTICE, line)
        finally:
            syslog.closelog()
    except OSError:
        pass
    log(line)
    return line


def running_ccci_daemons(proc_root: Path = Path("/proc")) -> list[str]:
    """Return any currently running CCCI daemon names via /proc/<pid>/comm and cmdline."""
    found: set[str] = set()
    try:
        for entry in proc_root.iterdir():
            if not entry.name.isdigit():
                continue
            try:
                comm = (entry / "comm").read_text(encoding="utf-8", errors="ignore").strip()
                if comm in CCCI_DAEMONS:
                    found.add(comm)
                    continue
            except OSError:
                pass
            try:
                raw_cmd = (entry / "cmdline").read_bytes()
                tokens = [Path(t).name for t in raw_cmd.decode("utf-8", errors="ignore").split("\x00") if t]
                for daemon in CCCI_DAEMONS:
                    if daemon in tokens:
                        found.add(daemon)
            except OSError:
                pass
    except OSError:
        pass
    return sorted(found)


def read_md1_state(boot_path: Path = CCCI_BOOT_PATH) -> str:
    """Read md1 state integer string from /sys/kernel/ccci/boot ('0' if absent, 'unknown' if unreadable)."""
    if not boot_path.exists():
        return "0"
    try:
        text = boot_path.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return "unknown"
    m = re.search(r"\bmd1:(\d+)\b", text)
    return m.group(1) if m else "unknown"


def check_ccci_insmod_gate(
    *,
    proc_modules: Path = Path("/proc/modules"),
    proc_root: Path = Path("/proc"),
    boot_path: Path = CCCI_BOOT_PATH,
    emit_fn=emit_sense_line,
) -> tuple[bool, str]:
    """Hard pre-insmod safety gate (post-#900/#901 RCU stall fix).

    If all five CCCI base modules are already loaded, returns (True, "already_loaded").
    Otherwise, refuses any CCCI insmod unless BOTH:
      1. neither ccci_mdinit nor ccci_rpcd is running, AND
      2. /sys/kernel/ccci/boot is absent or reports md1:0.
    On refusal, emits a noobia-sense line and returns (False, reason) so caller exits quietly.
    """
    loaded = loaded_modules(proc_modules)
    if all(m in loaded for m in CCCI_BASE_MODULES):
        return True, "already_loaded"

    daemons = running_ccci_daemons(proc_root)
    md1 = read_md1_state(boot_path)
    if daemons:
        reason = "daemon_running"
        detail = f"{','.join(daemons)} already running with missing CCCI modules (md1={md1})"
        emit_fn(3, "insmod.refused", {"reason": reason, "daemons": ",".join(daemons), "md1": md1},
                f"Refused CCCI module load: {detail}; needs a clean boot")
        return False, reason
    if md1 != "0":
        reason = "md1_not_idle"
        detail = f"modem state is md1:{md1} (expected md1:0) with missing CCCI modules"
        emit_fn(3, "insmod.refused", {"reason": reason, "md1": md1},
                f"Refused CCCI module load: {detail}; needs a clean boot")
        return False, reason
    return True, "ok"


def loaded_modules(proc_modules: Path = Path("/proc/modules")) -> set[str]:
    names: set[str] = set()
    try:
        for line in proc_modules.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.split()
            if parts:
                names.add(parts[0])
    except OSError:
        pass
    return names


def ensure_ccci_modules(
    modules_dir: Path = CCCI_MODULES_DIR,
    proc_modules: Path = Path("/proc/modules"),
    run=subprocess.run,
    prereq_dir: Path = DVFSRC_DIR,
) -> dict[str, str]:
    """Load mtk_dvfsrc (+ regulator), then the five CCCI baseband modules, in stock Android order.

    Bounded (timeout per insmod), idempotent, Principle-10 safe (never reboots).
    """
    loaded = loaded_modules(proc_modules)
    status: dict[str, str] = {}
    plan = [(m, prereq_dir / f) for m, f in CCCI_PREREQ_MODULES] + \
           [(m, modules_dir / f"{m}.ko") for m in CCCI_BASE_MODULES]
    for mod, ko_path in plan:
        if mod in loaded:
            log(f"Module {mod} already loaded.")
            status[mod] = "already_loaded"
            continue
        if not ko_path.is_file():
            log(f"Warning: CCCI module missing: {ko_path}")
            status[mod] = "missing"
            continue
        log(f"Inserting {ko_path}...")
        try:
            res = run(
                ["insmod", str(ko_path)],
                capture_output=True,
                text=True,
                timeout=INSMOD_TIMEOUT_S,
                check=False,
            )
            if res.returncode == 0:
                loaded.add(mod)
                status[mod] = "loaded"
            else:
                err = (res.stderr or res.stdout or "").strip()[:160]
                log(f"Warning: insmod {mod} returned {res.returncode}: {err}")
                status[mod] = f"failed:{res.returncode}"
        except (OSError, subprocess.SubprocessError) as exc:
            log(f"Warning: insmod {mod} error: {type(exc).__name__}: {exc}")
            status[mod] = f"error:{type(exc).__name__}"
    return status


def setup_partitions() -> None:
    log("Setting up by-name symlinks...")
    by_name_dir = Path("/dev/block/by-name")
    by_name_dir.mkdir(parents=True, exist_ok=True)
    bootdevice_dir = Path("/dev/block/bootdevice")
    bootdevice_dir.mkdir(parents=True, exist_ok=True)

    bootdevice_link = bootdevice_dir / "by-name"
    if not bootdevice_link.is_symlink() and not bootdevice_link.exists():
        try:
            bootdevice_link.symlink_to("/dev/block/by-name")
        except OSError:
            pass

    for name, target in BY_NAME_MAP.items():
        link_path = by_name_dir / name
        try:
            if link_path.is_symlink() or link_path.exists():
                link_path.unlink()
            link_path.symlink_to(target)
        except Exception as exc:
            log(f"Warning: failed symlinking {name} -> {target}: {exc}")


def setup_mounts() -> None:
    log("Setting up vendor mounts and permissions...")
    # sdc10 (nvdata) is sometimes marked read-only by kernel/LK
    subprocess.run(["blockdev", "--setrw", "/dev/sdc10"], check=False)

    for dev, mountpoint in VENDOR_MOUNTS:
        Path(mountpoint).mkdir(parents=True, exist_ok=True)
        # Check if already mounted
        res = subprocess.run(["mountpoint", "-q", mountpoint], check=False)
        if res.returncode != 0:
            log(f"Mounting {dev} at {mountpoint}...")
            subprocess.run(["mount", "-t", "ext4", dev, mountpoint], check=False)

    # Ensure nvdata is mounted read-write
    subprocess.run(["mount", "-o", "remount,rw", "/mnt/vendor/nvdata"], check=False)

    Path("/vendor/etc").mkdir(parents=True, exist_ok=True)
    for target, link in VENDOR_SYMLINKS:
        link_p = Path(link)
        try:
            if not link_p.is_symlink() and not link_p.exists():
                link_p.symlink_to(target)
        except Exception as exc:
            log(f"Warning: symlink {link} -> {target} failed: {exc}")

    # fstab
    if Path("/fstab.mt6983").exists() and not Path("/vendor/etc/fstab.mt6983").exists():
        try:
            subprocess.run(["cp", "/fstab.mt6983", "/vendor/etc/fstab.mt6983"], check=False)
        except OSError:
            pass


def ensure_amms_fix(
    modules_dir: Path = CCCI_MODULES_DIR,
    proc_modules: Path = Path("/proc/modules"),
    kallsyms: Path = Path("/proc/kallsyms"),
    run=subprocess.run,
) -> bool:
    if "lynx_amms_fix" in loaded_modules(proc_modules):
        log("lynx_amms_fix already loaded.")
        return True

    log("Resolving kallsyms addresses for AMMS v2 patch...")
    sib_addr = None
    smem_addr = None
    try:
        with open(kallsyms, encoding="utf-8", errors="ignore") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 3:
                    if parts[2] == "sib_info" and "[ccci_util_lib]" in line:
                        sib_addr = f"0x{parts[0]}"
                    elif parts[2] == "smem_amms_pos_size" and "[ccci_util_lib]" in line:
                        smem_addr = f"0x{parts[0]}"
    except OSError as exc:
        log(f"Failed reading {kallsyms}: {exc}")
        return False

    if sib_addr and smem_addr:
        candidates = (
            modules_dir / "lynx_amms_fix.ko",
            Path("/var/lib/noobia/modules/lynx_amms_fix.ko"),
            Path("/tmp/lynx_amms_fix.ko"),
        )
        mod_path = next((p for p in candidates if p.is_file()), None)
        if mod_path is not None:
            log(f"Inserting {mod_path} with sib_info_addr={sib_addr} smem_amms_pos_size_addr={smem_addr}...")
            try:
                res = run(
                    [
                        "insmod", str(mod_path),
                        f"sib_info_addr={sib_addr}",
                        f"smem_amms_pos_size_addr={smem_addr}",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=INSMOD_TIMEOUT_S,
                    check=False,
                )
                return res.returncode == 0
            except (OSError, subprocess.SubprocessError) as exc:
                log(f"Warning: insmod lynx_amms_fix error: {type(exc).__name__}: {exc}")
                return False
        else:
            log("Warning: lynx_amms_fix.ko not found!")
            return False
    else:
        log(f"Warning: could not resolve both addresses (sib={sib_addr}, smem={smem_addr})")
        return False


def ensure_remoteproc() -> None:
    log("Ensuring remoteproc SCP is running...")
    fw_dir = Path("/lib/firmware")
    fw_dir.mkdir(parents=True, exist_ok=True)
    scp_fw = fw_dir / "remoteproc_scp"
    src_fw = Path("/usr/local/lib/lynx/camera-fw/remoteproc_scp")
    if src_fw.exists() and not scp_fw.exists():
        try:
            scp_fw.symlink_to(src_fw)
        except OSError:
            pass

    rproc_state = Path("/sys/class/remoteproc/remoteproc1/state")
    if rproc_state.exists():
        try:
            state = rproc_state.read_text().strip()
            if state != "running":
                log(f"Starting remoteproc1 (current state: {state})...")
                rproc_state.write_text("start")
        except Exception as exc:
            log(f"remoteproc1 state check/start notice: {exc}")


def restart_daemons() -> None:
    log("Checking CCCI daemons...")
    # Kill any existing ccci daemons to reset state
    subprocess.run(["killall", "-9", "ccci_mdinit", "ccci_rpcd"], check=False)
    time.sleep(0.5)

    bin_dir = "/var/lib/noobia/ccci/bin"
    lib_dir = "/var/lib/noobia/ccci/lib64"
    linker = f"{bin_dir}/linker64"
    shim = f"{lib_dir}/liblynx_props.so"

    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = lib_dir
    env["LD_PRELOAD"] = shim

    log("Starting ccci_rpcd 0...")
    with open("/var/log/ccci_rpcd.log", "a") as out:
        subprocess.Popen(
            [linker, f"{bin_dir}/ccci_rpcd", "0"],
            env=env,
            stdout=out,
            stderr=out,
            start_new_session=True,
        )

    time.sleep(0.5)

    log("Starting ccci_mdinit 0...")
    with open("/var/log/ccci_mdinit.log", "a") as out:
        subprocess.Popen(
            [linker, f"{bin_dir}/ccci_mdinit", "0"],
            env=env,
            stdout=out,
            stderr=out,
            start_new_session=True,
        )


def wait_for_modem(timeout: int = 25) -> bool:
    log(f"Waiting up to {timeout}s for modem boot (md1:4 / READY)...")
    boot_path = Path("/sys/kernel/ccci/boot")
    start = time.monotonic()
    last_state = ""
    while time.monotonic() - start < timeout:
        if boot_path.exists():
            try:
                state = boot_path.read_text().strip()
                if state != last_state:
                    log(f"Baseband status: {state}")
                    last_state = state
                if "md1:4" in state:
                    return True
            except OSError:
                pass
        time.sleep(1)
    return False


def send_at(fd: int, cmd: str, timeout: float = 3.0) -> list[str]:
    # Flush
    while True:
        r, _, _ = select.select([fd], [], [], 0.05)
        if not r:
            break
        try:
            os.read(fd, 4096)
        except OSError:
            break

    cmd_bytes = (cmd.strip() + "\r\n").encode("utf-8")
    try:
        os.write(fd, cmd_bytes)
    except OSError as exc:
        log(f"write error on {redact_secrets(cmd)}: {exc}")
        return []

    lines: list[str] = []
    buf = b""
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        r, _, _ = select.select([fd], [], [], 0.1)
        if not r:
            continue
        try:
            chunk = os.read(fd, 1024)
        except Exception:
            break
        if not chunk:
            break
        buf += chunk
        while b"\n" in buf:
            line_bytes, buf = buf.split(b"\n", 1)
            line = line_bytes.decode("utf-8", errors="replace").strip()
            if line:
                lines.append(line)
                if line in ("OK", "ERROR") or line.startswith("+CME ERROR:"):
                    return lines
    return lines


def unlock_sim_if_needed(
    send_fn,
    *,
    pin: str | None = None,
    latch_path: Path = PIN_FAILED_LATCH,
) -> bool:
    """Check AT+CPIN? and unlock only if a PIN is explicitly configured and no failure latch exists.

    Safety invariants:
    - Never hardcodes or guesses a PIN.
    - Never retries after a single failure until a human removes `latch_path`.
    - Never logs PIN digits.
    """
    log("Checking PIN status (AT+CPIN?)...")
    res = send_fn("AT+CPIN?")
    log(f"CPIN? -> {res}")
    if any("READY" in l for l in res):
        return True
    if not any("SIM PIN" in l for l in res):
        log(f"SIM not ready and not requesting SIM PIN (response: {res}); refusing to guess.")
        return False
    if latch_path.exists():
        log(f"SIM PIN failure latch active ({latch_path}); refusing to retry until a human clears it.")
        return False
    if not pin:
        log(f"SIM requires PIN, but no SIM_PIN configured in {CELLULAR_CONF}; sending nothing.")
        return False
    if not re.fullmatch(r"\d{4,8}", pin):
        log("Configured SIM_PIN format invalid (expected 4-8 digits); sending nothing.")
        return False

    log("Unlocking SIM with configured PIN...")
    unlock_res = send_fn(f'AT+CPIN="{pin}"')
    safe_res = [redact_secrets(l) for l in unlock_res]
    log(f"CPIN unlock result -> {safe_res}")
    if any(l.strip() == "OK" for l in safe_res):
        return True

    reason = "; ".join(safe_res)[:160] or "no_ok_response"
    _write_pin_failed_latch(latch_path, reason)
    log(f"SIM PIN unlock failed; latched {latch_path} so future boots will never lock the SIM.")
    return False


def configure_cellular(
    pin: str | None = None,
    apn: str | None = None,
    *,
    conf_path: Path = CELLULAR_CONF,
    latch_path: Path = PIN_FAILED_LATCH,
) -> bool:
    conf = load_cellular_conf(conf_path)
    pin = conf.get("pin") if pin is None else pin
    apn = conf.get("apn") if apn is None else apn

    tty_path = "/dev/ttyC0"
    if not Path(tty_path).exists():
        log(f"Error: {tty_path} not found.")
        return False

    log(f"Opening AT terminal on {tty_path}...")
    try:
        fd = os.open(tty_path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    except Exception as exc:
        log(f"Failed to open {tty_path}: {exc}")
        return False

    try:
        log("Testing AT...")
        res = send_at(fd, "AT")
        log(f"AT -> {res}")

        log("Activating full radio (AT+CFUN=1)...")
        res = send_at(fd, "AT+CFUN=1")
        log(f"CFUN=1 -> {res}")
        time.sleep(1.0)

        if not unlock_sim_if_needed(lambda cmd: send_at(fd, cmd), pin=pin, latch_path=latch_path):
            return False
        time.sleep(1.0)

        if not apn:
            log(f"SIM ready; no APN configured in {conf_path}, skipping PDP activation.")
            return True

        # Enable MediaTek data path (NEVER send AT+EDALLOW?, which hangs the AT channel).
        log("Enabling MediaTek data allow (AT+EDALLOW=1)...")
        res = send_at(fd, "AT+EDALLOW=1", timeout=5.0)
        log(f"EDALLOW -> {res}")

        log("Configuring APN from private cellular.conf...")
        res = send_at(fd, f'AT+CGDCONT=1,"IP","{apn}"')
        log(f"CGDCONT -> {[redact_secrets(l) for l in res]}")

        # Wait up to CEREG_WAIT_S for LTE registration (CEREG stat 1=home or 5=roaming).
        # 2026-12-05: after a fresh SIM unlock, registration took more than 30 s (#909).
        log(f"Waiting up to {CEREG_WAIT_S:.0f}s for LTE registration (AT+CEREG?)...")
        reg_deadline = time.monotonic() + CEREG_WAIT_S
        registered = False
        while time.monotonic() < reg_deadline:
            cereg = send_at(fd, "AT+CEREG?", timeout=3.0)
            if any(re.search(r"\+CEREG:\s*\d+,\s*[15]\b", l) for l in cereg):
                log(f"LTE registered: {cereg}")
                registered = True
                break
            time.sleep(2.0)
        if not registered:
            log(f"Notice: LTE registration not confirmed within {CEREG_WAIT_S:.0f}s; proceeding with attach/PDP attempt.")

        log("Attaching to packet domain (AT+CGATT=1)...")
        res = send_at(fd, "AT+CGATT=1", timeout=8.0)
        log(f"CGATT -> {res}")

        log("Activating PDP context (AT+CGACT=1,1)...")
        cgact_res = send_at(fd, "AT+CGACT=1,1", timeout=10.0)
        log(f"CGACT -> {[redact_secrets(l) for l in cgact_res]}")
        if not any(l.strip() == "OK" for l in cgact_res):
            log("CGACT did not return OK; one retry in 5 s...")
            time.sleep(5.0)
            cgact_res = send_at(fd, "AT+CGACT=1,1", timeout=10.0)
            log(f"CGACT retry -> {[redact_secrets(l) for l in cgact_res]}")

        iface = parse_eif_interface(cgact_res, default="ccmni0")
        log(f"Selected data interface: {iface}")

        log("Querying assigned IP (AT+CGPADDR=1)...")
        res = send_at(fd, "AT+CGPADDR=1", timeout=5.0)
        log(f"CGPADDR -> {res}")

        ip_addr = None
        for l in res:
            if "+CGPADDR:" in l:
                parts = l.split(",")
                if len(parts) > 1:
                    ip_addr = parts[1].replace('"', '').strip()

        if ip_addr and re.match(r"^\d+\.\d+\.\d+\.\d+$", ip_addr):
            log(f"Acquired Cellular IP: {ip_addr} on {iface}")
            # Configure network interface
            subprocess.run(["ip", "link", "set", iface, "up"], check=False)
            # Remove any stale IP on iface
            subprocess.run(["ip", "addr", "flush", "dev", iface], check=False)
            subprocess.run(["ip", "addr", "add", f"{ip_addr}/32", "dev", iface], check=False)
            # Routing table 100 for cellular
            subprocess.run(["ip", "rule", "del", "from", ip_addr, "table", "100"], check=False)
            subprocess.run(["ip", "rule", "add", "from", ip_addr, "table", "100"], check=False)
            subprocess.run(["ip", "route", "replace", "default", "dev", iface, "table", "100"], check=False)
            notify_interface_up(lambda cmd: send_at(fd, cmd, timeout=5.0), iface)
            log(f"Network interface {iface} successfully configured!")
            return True
        else:
            log(f"Notice: No valid IPv4 returned yet ({ip_addr}).")
            return False

    finally:
        os.close(fd)


def main(
    disable_switch: Path = DISABLE_SWITCH,
    *,
    proc_modules: Path = Path("/proc/modules"),
    proc_root: Path = Path("/proc"),
    boot_path: Path = CCCI_BOOT_PATH,
    emit_fn=emit_sense_line,
) -> int:
    if disable_switch.exists():
        log(f"Cellular bringup disabled by {disable_switch}; exiting quietly.")
        return 0
    allowed, reason = check_ccci_insmod_gate(
        proc_modules=proc_modules,
        proc_root=proc_root,
        boot_path=boot_path,
        emit_fn=emit_fn,
    )
    if not allowed:
        log(f"Safety gate refused CCCI insmod ({reason}); exiting quietly with no kill or retry.")
        return 0
    setup_partitions()
    setup_mounts()
    ensure_remoteproc()
    mods = ensure_ccci_modules(proc_modules=proc_modules)
    if mods.get("ccci_dpmaif") not in ("loaded", "already_loaded"):
        emit_fn(3, "data_path.missing", {"ccci_dpmaif": mods.get("ccci_dpmaif", "unknown")},
                "ccci_dpmaif did not load: the modem can register but mobile data will get no downlink")
    ensure_amms_fix(proc_modules=proc_modules)
    restart_daemons()
    ready = wait_for_modem(timeout=20)
    if not ready:
        log("Modem did not reach md1:4 within timeout. Checking status...")
    configured = configure_cellular()
    log(f"Cellular bringup completed: ready={ready}, configured={configured}")
    return 0 if configured else 1


if __name__ == "__main__":
    sys.exit(main())
