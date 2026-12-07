#!/usr/bin/env python3
"""Build a rescue-only V55 boot image from Lynx's exact live V53 image.

Offline builder: never contacts the phone and never flashes a partition.
"""

import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import struct
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
PORT = ROOT / "linux-port"
sys.path.insert(0, str(PORT))
import build_health_stage_candidate as stage
from image_formats import read_boot_v4, read_newc, require
from ramdisk_codec import decompress

PARENT = PORT / "artifacts/bt-precal-settle-v53-offline/nord3-bt-precal-settle-v53-untested.img"
OUT = PORT / "artifacts/principle10-v55w-offline"
PARENT_SHA = "c047455271828cf9bfa90984eea121d8ede8754f6297fc06f33f1e99fb23c75e"
EXPECTED = {
    ("primary", "init"): "b560f233f5ecf838b5e948d0cd3685b676a84f3097adb00d2c8bfa6e5446ab1f",
    ("primary", "bin/boot-proof-reboot"): "d711b7b7c7fbea49a25bbe4706bf88bf03b90363330366e1502c0c47ad2bd5ad",
    ("supplement", "etc/lynx/openrc-handoff-guard.sh"): "3b669e0e130474a4c6b4458b54d0a6f1cd372d145c1c0da372b13a1edeb31fb5",
    ("supplement", "etc/lynx/persistent-openrc-handoff.sh"): "efa8fa664943902301358df80a948f289690d2714995ee94d89be612083ca5b3",
    ("supplement", "etc/lynx/wifi-runtime.sh"): "c54f9e396b0a492bad58ad3f7697756503ad3f30b8e1b9d5382c83e9b7afff22",
    ("supplement", "etc/lynx/autonomous-health-local-handoff.sh"): "5e8453cb9da41f8f5391c82e20305f87f1da858d160fcac89502df976229ca4d",
    ("supplement", "usr/libexec/lynx/autonomous-health-start.sh"): "caafb8faa93c7ab26f3adf8fa52a657a3b94aefe7159ab13a328e3fbed853cb2",
    ("supplement", "usr/share/lynx/health-inputs.tar.gz"): "f39206d1d7f1254f9d3ad1dad4daf2d7a1f45f203b378bd3c265c24eb67df045",
    ("supplement", "usr/share/lynx/health-inputs.sha256"): "ac7fbc085a8869ce0cc707830ecd3f9c950e6ed9f06e9d1bd7e79a566e0acea6",
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def replace_once(data: bytes, old: bytes, new: bytes) -> bytes:
    require(data.count(old) == 1, f"expected one occurrence of {old[:70]!r}")
    return data.replace(old, new)


# Gwyn #864: the narrow "poweroff -f" scan alone is not proof of cleanness.
# Every text member, top level and nested, must have no unallowlisted line
# mentioning a shutdown word, and no sysrq or watchdog-device access.
BROAD_SCAN = {
    "poweroff": re.compile(rb"poweroff", re.IGNORECASE),
    "reboot": re.compile(rb"reboot", re.IGNORECASE),
    "halt": re.compile(rb"\bhalt\b"),
    "shutdown": re.compile(rb"shutdown", re.IGNORECASE),
    "sysrq": re.compile(rb"sysrq", re.IGNORECASE),
    "watchdog": re.compile(rb"/dev/watchdog"),
}
# Known-safe lines: log strings, event names, comments, devicetree and
# module names. An entry only passes a line in which it appears verbatim.
BROAD_ALLOWLIST = (
    b"NO_POWEROFF",
    b"NOT_POWEROFF",
    b"old automatic reboot helper is deliberately inert",
    b"LEGACY_REBOOT_HELPER_REFUSED",
    b"REQUESTING_ONE_SUPPORTED_BOOTLOADER_REBOOT",
    b"reboot-mode",
    b"watchdog@1c007000",
    b"NO_OUTER_SHUTDOWN_TIMER",
    b"CHARGER_SHUTDOWN_REMOVED",
    b"no poweroff, no reboot, ever",
    b"AUTOMATIC_REBOOT_CANCELLED",
    b"no shutdown timer",
    b"Existing temperature shutdown watchers stay on",
    b"no elapsed-time shutdown",
    b"WFI_FALLBACK_ACTIVE_UNTIL_RESTORE_OR_REBOOT",
)


def broad_scan_members(where: str, data_by_name) -> None:
    for name, data in sorted(data_by_name.items()):
        if b"\0" in data or len(data) > 1_000_000:
            continue
        for line in data.split(b"\n"):
            if any(pattern.search(line) for pattern in BROAD_SCAN.values()):
                require(any(allowed in line for allowed in BROAD_ALLOWLIST),
                        f"unreviewed shutdown-word line in {where}/{name}: {line[:120]!r}")


def patch_init(init: bytes) -> bytes:
    marker = b"log 'V44_HEALTH_READY; THREE_PASS_OPENRC_TRIAL'\n"
    require(init.count(marker) == 1, "V53 tail boundary changed")
    prefix, old_tail = init.split(marker, 1)
    require(old_tail.endswith(b"/bin/boot-proof-reboot\nstop\n"), "V53 tail end changed")
    timer = (b"( $BB sleep 420; log 'V41_OUTER_DEADLINE_POWER_OFF';\n"
             b"  $BB poweroff -f; /bin/boot-proof-reboot ) \\\n"
             b"    >/run/lynx/v40-outer-timer.log 2>&1 </dev/null &\n"
             b"v40_outer_timer=$!\n"
             b"printf '%s\\n' \"$v40_outer_timer\" > /run/lynx/v40-outer-timer.pid || stop\n")
    prefix = replace_once(prefix, timer, b"log 'V55_NO_OUTER_SHUTDOWN_TIMER; RESCUE_REMAINS_ACTIVE'\n")
    reboot = (b"    log 'BOOTSTRAP_REQUESTING_ONE_SUPPORTED_BOOTLOADER_REBOOT'\n"
              b"    /bin/boot-proof-reboot\n"
              b"    log 'BOOTSTRAP_REBOOT_RETURNED; NO_RETRY'\n"
              b"    return 1\n")
    prefix = replace_once(prefix, reboot,
                          b"    log 'BOOTSTRAP_FAILED; BUSYBOX_RESCUE_ACTIVE'\n    return 1\n")
    # A routine Alpine version update must not itself strand Lynx in rescue.
    prefix = replace_once(prefix,
                          b'[ "$($BB cat "$diag_root/etc/alpine-release")" = 3.24.2 ]',
                          b'[ -s "$diag_root/etc/alpine-release" ]')
    # Six top-level fail branches used to hard power off, then invoke a reboot
    # helper if the poweroff syscall returned. Every branch already ends in stop.
    pattern = rb"(?m)^([ \t]*)\$BB poweroff -f\n\1/bin/boot-proof-reboot\n\1stop$"
    prefix, count = re.subn(pattern, rb"\1stop", prefix)
    require(count == 6, f"expected six early poweroff branches, found {count}")
    prefix = prefix.replace(b"POWER_OFF_REQUESTED", b"BUSYBOX_RESCUE_ACTIVE")
    tail = (PORT / "lynx-v55-local-openrc-tail.sh").read_bytes()
    result = prefix + tail
    require(b"poweroff -f" not in result and b"/bin/boot-proof-reboot" not in result,
            "init still has an autonomous power path")
    require(b"v40_outer_timer" not in result, "outer timer still referenced")
    return result


def patch_health_start(data: bytes) -> bytes:
    timer = (b"# An independent timer is deliberately never cancelled on a failed step. If a\n"
             b"# kernel module probe blocks the child, this timer still requests power-off.\n"
             b"( \"$BB\" sleep 180; say 'STARTUP_TIMEOUT_POWER_OFF'; \"$BB\" poweroff -f ) \\\n"
             b"    > \"$RUN/health-bootstrap/timer.log\" 2>&1 < /dev/null &\n"
             b"timer=$!\n"
             b"printf '%s\\n' \"$timer\" > \"$RUN/health-bootstrap/timer.pid\"\n")
    data = replace_once(data, timer,
                        b"# V55: a failed bootstrap stays in BusyBox rescue; no shutdown timer.\n")
    data = replace_once(data,
                        b"kill \"$timer\" || fail 'startup timer cannot be cancelled'\n"
                        b"wait \"$timer\" 2>/dev/null || true\n", b"")
    # Keep one bootstrap attempt: modules and state files cannot safely be
    # installed twice. Only valid-but-warm readings wait for passive cooling.
    data = replace_once(data, b"fail() { say \"FAILED $*\"; exit 1; }\n",
                        b"""fail() { say "FAILED $*"; exit 1; }
thermal_wait_heartbeat() {
    IFS=' ' read -r wait_uptime wait_rest < /proc/uptime || fail 'uptime unreadable'
    wait_uptime=${wait_uptime%%.*}
    case "$wait_uptime" in ''|*[!0-9]*) fail 'invalid uptime';; esac
    printf '%s\n' "$wait_uptime" > "$RUN/health-bootstrap/thermal-wait.tmp" || fail 'wait marker write failed'
    "$BB" mv "$RUN/health-bootstrap/thermal-wait.tmp" "$RUN/health-bootstrap/thermal-wait" || fail 'wait marker move failed'
}
wait_cpu_temperature_guard() {
    ok=0 invalid=0 wait_n=0
    while :; do
        if lynx_cpu_temperature_guard; then
            invalid=0 wait_n=0
            ok=$((ok+1))
            thermal_wait_heartbeat
            [ "$ok" -ge 5 ] && break
            "$BB" sleep 1
        else
            guard_status=$?
            ok=0
            if [ "$guard_status" = 1 ]; then
                invalid=0
                wait_n=$((wait_n+1))
                if [ "$wait_n" -le 6 ] || [ "$((wait_n % 6))" -eq 0 ]; then
                    say "CPU_TEMPERATURE_GUARD_WAIT max_millidegrees=${cpu_highest:-unknown}; BUSYBOX_RESCUE_ACTIVE"
                fi
                thermal_wait_heartbeat
                "$BB" sleep 10
            else
                wait_n=0
                invalid=$((invalid+1))
                if [ "$invalid" -le 30 ] || [ "$((invalid % 6))" -eq 0 ]; then
                    say "CPU_TEMPERATURE_GUARD_RETRY invalid=$invalid"
                fi
                thermal_wait_heartbeat
                if [ "$invalid" -le 30 ]; then "$BB" sleep 1; else "$BB" sleep 10; fi
            fi
        fi
    done
}
wait_once_stable() {
    label=$1 script=$2
    ok=0 invalid=0
    while :; do
        if "$BB" sh "$script" --once; then
            invalid=0
            ok=$((ok+1))
            thermal_wait_heartbeat
            [ "$ok" -ge 5 ] && break
            "$BB" sleep 1
        else
            ok=0
            invalid=$((invalid+1))
            if [ "$invalid" -le 30 ] || [ "$((invalid % 6))" -eq 0 ]; then
                say "ONCE_CHECK_RETRY label=$label invalid=$invalid"
            fi
            thermal_wait_heartbeat
            if [ "$invalid" -le 30 ]; then "$BB" sleep 1; else "$BB" sleep 10; fi
        fi
    done
}
""")
    data = replace_once(
        data,
        b"load_module() {\n    name=$1 file=$2\n    shift 2\n",
        b"load_module() {\n    thermal_wait_heartbeat\n    name=$1 file=$2\n    shift 2\n",
    )
    data = replace_once(
        data,
        b"launch() {\n    name=$1\n",
        b"launch() {\n    thermal_wait_heartbeat\n    name=$1\n",
    )
    for reason in (b"sensor temperature guard refused",
                   b"CPU frequency temperature guard refused",
                   b"gauge temperature guard refused"):
        data = replace_once(data,
                            b"lynx_cpu_temperature_guard || fail '" + reason + b"'",
                            b"wait_cpu_temperature_guard")
    for script_path, reason in (
        (b"$RUN/thermal-watch.sh", b"thermal watcher sample refused"),
        (b"$RUN/battery-watch.sh", b"battery watcher first sample refused"),
        (b"$RUN/lynx-health-supervisor.sh", b"final health check refused"),
        (b"$RUN/lynx-health-supervisor.sh", b"health supervisor postcheck refused"),
    ):
        data = replace_once(
            data,
            b'"$BB" sh "' + script_path + b'" --once || fail \'' + reason + b"'",
            b'wait_once_stable \'' + reason + b'\' "' + script_path + b'"',
        )
    battery_old = b""""$BB" cat "$GAUGE/battery_snapshot" > "$RUN/health-bootstrap/first-battery" ||
    fail 'battery snapshot unavailable'
for field in temperature_error voltage_error current_error capacity_error; do
    "$BB" grep -Fxq "$field=0" "$RUN/health-bootstrap/first-battery" ||
        fail "battery sample error: $field"
done
"$BB" grep -Fxq 'gauge_device_type=42495' "$RUN/health-bootstrap/first-battery" ||
    fail 'battery snapshot identity mismatch'
temp=$("$BB" sed -n 's/^temperature_millidegrees_celsius=//p' "$RUN/health-bootstrap/first-battery")
capacity=$("$BB" sed -n 's/^capacity_percent=//p' "$RUN/health-bootstrap/first-battery")
case "$temp:$capacity" in *[!0-9:]*|'':*|*:'') fail 'invalid battery numbers';; esac
[ "$temp" -gt 0 ] && [ "$temp" -lt 35000 ] || fail 'battery too warm for startup'
[ "$capacity" -ge 20 ] && [ "$capacity" -le 100 ] || fail 'battery reserve too low'
"""
    battery_new = b"""read_boot_battery() {
    battery_reason=''
    "$BB" cat "$GAUGE/battery_snapshot" > "$RUN/health-bootstrap/first-battery" || {
        battery_reason='battery snapshot unavailable'; return 2; }
    for field in temperature_error voltage_error current_error capacity_error; do
        "$BB" grep -Fxq "$field=0" "$RUN/health-bootstrap/first-battery" || {
            battery_reason="battery sample error: $field"; return 2; }
    done
    gauge_type=$("$BB" sed -n 's/^gauge_device_type=//p' "$RUN/health-bootstrap/first-battery")
    case "$gauge_type" in
        '') battery_reason='battery snapshot identity missing'; return 2;;
        42495) ;;
        *) battery_reason="battery snapshot identity mismatch: $gauge_type"; return 4;;
    esac
    temp=$("$BB" sed -n 's/^temperature_millidegrees_celsius=//p' "$RUN/health-bootstrap/first-battery")
    capacity=$("$BB" sed -n 's/^capacity_percent=//p' "$RUN/health-bootstrap/first-battery")
    case "$temp:$capacity" in *[!0-9:]*|'':*|*:'') battery_reason='invalid battery numbers'; return 2;; esac
    [ "$temp" -gt 0 ] && [ "$temp" -le 125000 ] || { battery_reason='invalid battery temperature'; return 2; }
    [ "$capacity" -le 100 ] || { battery_reason='invalid battery capacity'; return 2; }
    [ "$capacity" -ge 20 ] || return 3
    [ "$temp" -lt 45000 ] || return 1
    return 0
}
batt_ok=0 batt_invalid=0 batt_wait=0
while :; do
    if read_boot_battery; then
        batt_invalid=0 batt_wait=0
        batt_ok=$((batt_ok+1))
        thermal_wait_heartbeat
        [ "$batt_ok" -ge 5 ] && break
        "$BB" sleep 1
    else
        batt_status=$?
        batt_ok=0
        if [ "$batt_status" = 4 ]; then
            fail "$battery_reason"
        elif [ "$batt_status" = 1 ]; then
            batt_invalid=0
            batt_wait=$((batt_wait+1))
            if [ "$batt_wait" -le 6 ] || [ "$((batt_wait % 6))" -eq 0 ]; then
                say "BATTERY_STARTUP_WAIT temperature_millidegrees=$temp"
            fi
            thermal_wait_heartbeat
            "$BB" sleep 10
        elif [ "$batt_status" = 3 ]; then
            batt_invalid=0
            batt_wait=$((batt_wait+1))
            if [ "$batt_wait" -le 6 ] || [ "$((batt_wait % 6))" -eq 0 ]; then
                say "BATTERY_RESERVE_WAIT capacity_percent=$capacity"
            fi
            thermal_wait_heartbeat
            "$BB" sleep 10
        else
            batt_wait=0
            batt_invalid=$((batt_invalid+1))
            if [ "$batt_invalid" -le 30 ] || [ "$((batt_invalid % 6))" -eq 0 ]; then
                say "BATTERY_STARTUP_RETRY invalid=$batt_invalid reason=$battery_reason"
            fi
            thermal_wait_heartbeat
            if [ "$batt_invalid" -le 30 ]; then "$BB" sleep 1; else "$BB" sleep 10; fi
        fi
    fi
done
"""
    data = replace_once(data, battery_old, battery_new)
    cooling_old = b"""cooling_temperature_ready() {
    cpu=0 soc=0
    for zone in /sys/class/thermal/thermal_zone*; do
        [ -r "$zone/type" ] && [ -r "$zone/temp" ] || continue
        kind=$(cat "$zone/type") || return 1
        case "$kind" in soc_max) soc=$((soc+1));; cpu_*) cpu=$((cpu+1));; *) continue;; esac
        value=$(cat "$zone/temp") || return 1
        case "$value" in ''|*[!0-9]*) return 1;; esac
        [ "$value" -gt 0 ] && [ "$value" -lt 40000 ] || return 1
    done
    [ "$soc" -ge 1 ] && [ "$cpu" -ge 2 ]
}
cool_ready=0
for attempt in 1 2 3 4 5 6; do
    if cooling_temperature_ready; then
        cool_ready=1
        break
    fi
    say "COOLING_TEMPERATURE_WAIT attempt=$attempt"
    "$BB" sleep 10
done
[ "$cool_ready" = 1 ] || fail 'cooling temperature deadline exceeded'
"""
    cooling_new = b"""cooling_temperature_ready() {
    cpu=0 soc=0 hot=0 cool_max=0
    for zone in /sys/class/thermal/thermal_zone*; do
        [ -r "$zone/type" ] && [ -r "$zone/temp" ] || continue
        kind=$(cat "$zone/type") || return 2
        case "$kind" in soc_max) soc=$((soc+1));; cpu_*) cpu=$((cpu+1));; *) continue;; esac
        value=$(cat "$zone/temp") || return 2
        case "$value" in ''|*[!0-9]*) return 2;; esac
        [ "$value" -gt 0 ] && [ "$value" -le 125000 ] || return 2
        [ "$value" -le "$cool_max" ] || cool_max=$value
        [ "$value" -lt 60000 ] || hot=1
    done
    [ "$soc" -ge 1 ] && [ "$cpu" -ge 2 ] || return 2
    [ "$hot" = 0 ]
}
wait_cooling_temperature_ready() {
    cool_ok=0 cool_invalid=0 cool_attempt=0
    while :; do
        if cooling_temperature_ready; then
            cool_invalid=0 cool_attempt=0
            cool_ok=$((cool_ok+1))
            thermal_wait_heartbeat
            [ "$cool_ok" -ge 5 ] && break
            "$BB" sleep 1
        else
            cool_status=$?
            cool_ok=0
            if [ "$cool_status" = 1 ]; then
                cool_invalid=0
                cool_attempt=$((cool_attempt+1))
                if [ "$cool_attempt" -le 6 ] || [ "$((cool_attempt % 6))" -eq 0 ]; then
                    say "COOLING_TEMPERATURE_WAIT attempt=$cool_attempt max_millidegrees=$cool_max"
                fi
                thermal_wait_heartbeat
                "$BB" sleep 10
            else
                cool_attempt=0
                cool_invalid=$((cool_invalid+1))
                if [ "$cool_invalid" -le 30 ] || [ "$((cool_invalid % 6))" -eq 0 ]; then
                    say "COOLING_TEMPERATURE_RETRY invalid=$cool_invalid"
                fi
                thermal_wait_heartbeat
                if [ "$cool_invalid" -le 30 ]; then "$BB" sleep 1; else "$BB" sleep 10; fi
            fi
        fi
    done
}
"""
    data = replace_once(data, cooling_old, cooling_new)
    cooling_launch_old = b"""cooling_started=0
for attempt in 1 2 3; do
    [ ! -e "$RUN/thermal-cooling-watch" ] || fail 'cooling startup already attempted'
    "$BB" nohup "$BB" sh "$RUN/thermal-cooling-watch.sh" --run \\
        >> "$RUN/thermal-cooling-watch.log" 2>&1 < /dev/null &
    cooling_pid=$!
    "$BB" sleep 1
    if [ -r "$RUN/thermal-cooling-watch/pid" ] &&
       [ "$(cat "$RUN/thermal-cooling-watch/pid")" = "$cooling_pid" ] &&
       [ -f "$RUN/thermal-cooling-watch/ready" ] && kill -0 "$cooling_pid"; then
        cooling_started=1
        break
    fi
    kill -0 "$cooling_pid" 2>/dev/null && fail 'cooling watcher alive without ready marker'
    wait "$cooling_pid" 2>/dev/null || true
    [ ! -e "$RUN/thermal-cooling-watch" ] || fail 'cooling watcher left partial state'
    say "COOLING_WATCH_CLEAN_RETRY attempt=$attempt"
    [ "$attempt" = 3 ] || "$BB" sleep 5
done
[ "$cooling_started" = 1 ] || fail 'cooling watcher did not become ready'
"""
    cooling_launch_new = b"""cooling_retry=0
while :; do
    wait_cooling_temperature_ready
    thermal_wait_heartbeat
    [ ! -e "$RUN/thermal-cooling-watch" ] || fail 'cooling startup already attempted'
    "$BB" nohup "$BB" sh "$RUN/thermal-cooling-watch.sh" --run \\
        >> "$RUN/thermal-cooling-watch.log" 2>&1 < /dev/null &
    cooling_pid=$!
    "$BB" sleep 1
    if [ -r "$RUN/thermal-cooling-watch/pid" ] &&
       [ "$(cat "$RUN/thermal-cooling-watch/pid")" = "$cooling_pid" ] &&
       [ -f "$RUN/thermal-cooling-watch/ready" ] && kill -0 "$cooling_pid"; then
        break
    fi
    kill -0 "$cooling_pid" 2>/dev/null && fail 'cooling watcher alive without ready marker'
    wait "$cooling_pid" 2>/dev/null || true
    [ ! -e "$RUN/thermal-cooling-watch" ] || fail 'cooling watcher left partial state'
    cooling_retry=$((cooling_retry+1))
    if [ "$cooling_retry" -le 6 ] || [ "$((cooling_retry % 6))" -eq 0 ]; then
        say "COOLING_WATCH_CLEAN_RETRY attempt=$cooling_retry"
    fi
    thermal_wait_heartbeat
    "$BB" sleep 5
done
"""
    data = replace_once(data, cooling_launch_old, cooling_launch_new)
    data = replace_once(data,
                        b"# Its tested startup guard requires every CPU/SoC reading below 40\xc2\xb0C. Wait\n"
                        b"# briefly for passive cooling. Launch only once, after a read-only check.\n",
                        b"# Its startup guard requires every CPU/SoC reading below 60\xc2\xb0C. Wait\n"
                        b"# for passive cooling while rescue SSH remains reachable. Launch only once.\n")
    data = replace_once(data,
                        b"# The watcher independently rechecks <40\xc2\xb0C just before acquiring cooling\n",
                        b"# The watcher independently rechecks <65\xc2\xb0C just before acquiring cooling\n")
    data = replace_once(data, b"install_script thermal-watch.sh\n",
                        b"install_script guard-policy-v55.sh\ninstall_script thermal-watch.sh\n")
    return data


def patch_openrc_handoff_guard(data: bytes, watcher_shas: dict[str, str]) -> bytes:
    """Update V53 watcher SHA pins and startup thermal limits (battery <45C, CPU/SoC <60C)."""
    pins = (
        ("scripts/thermal-watch.sh",
         b"THERMAL_WATCH_SHA=dacb8380a8210db439e6abc30d16477e727bea40fb9f3c2798601850ae4c0c35\n",
         b"THERMAL_WATCH_SHA="),
        ("scripts/battery-watch.sh",
         b"BATTERY_WATCH_SHA=4c575f30a530821cbc3fc9f4aa0cce0bfb5a1d44eebd60f95f7b5cf2cdc8520e\n",
         b"BATTERY_WATCH_SHA="),
        ("scripts/thermal-cooling-watch.sh",
         b"COOLING_WATCH_SHA=5310290b6a8e981e2250910fb5b4b54428a1faa6b1f6177e36f5be2aade1233b\n",
         b"COOLING_WATCH_SHA="),
    )
    for name, old, prefix in pins:
        digest = watcher_shas[name]
        require(re.fullmatch(r"[0-9a-f]{64}", digest) is not None, f"invalid digest for {name}")
        data = replace_once(data, old, prefix + digest.encode() + b"\n")
    data = replace_once(
        data,
        b"    [ \"$battery_temp\" -lt 35000 ] || { fail 'battery temperature is not below 35C'; return 1; }\n",
        b"    [ \"$battery_temp\" -lt 45000 ] || { fail 'battery temperature is not below 45C'; return 1; }\n",
    )
    data = replace_once(
        data,
        b"    # Repeat the thermal reading check at the handoff boundary. Keep the stricter\n"
        b"    # <40C initial condition used by the tested cooling watcher.\n",
        b"    # Repeat the thermal reading check at the handoff boundary. Keep the\n"
        b"    # <60C startup condition matching autonomous-health-start.sh.\n",
    )
    data = replace_once(
        data,
        b"    [ \"$thermal_count\" -ge 3 ] && [ \"$thermal_max\" -lt 40000 ] || { fail 'CPU/SoC temperatures must all be below 40C'; return 1; }\n",
        b"    [ \"$thermal_count\" -ge 3 ] && [ \"$thermal_max\" -lt 60000 ] || { fail 'CPU/SoC temperatures must all be below 60C'; return 1; }\n",
    )
    return data


def verify_handoff_guard_pins(guard_data: bytes, health_archive: bytes) -> None:
    """Self-check: confirm openrc-handoff-guard.sh pins match the image's own watchers."""
    with tarfile.open(fileobj=io.BytesIO(health_archive), mode="r:gz") as tar:
        actual = {
            "THERMAL_WATCH_SHA": sha(tar.extractfile("scripts/thermal-watch.sh").read()),
            "BATTERY_WATCH_SHA": sha(tar.extractfile("scripts/battery-watch.sh").read()),
            "COOLING_WATCH_SHA": sha(tar.extractfile("scripts/thermal-cooling-watch.sh").read()),
        }
    text = guard_data.decode("utf-8")
    for var, expected in actual.items():
        matches = re.findall(rf"^{var}=([0-9a-f]{{64}})$", text, flags=re.MULTILINE)
        require(matches == [expected],
                f"openrc-handoff-guard.sh {var} mismatch: {matches!r} != {expected}")


def patch_health_inputs(archive: bytes) -> bytes:
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as source:
        members = [(member, source.extractfile(member).read() if member.isfile() else None)
                   for member in source.getmembers()]
    changes = {
        "scripts/battery-watch.sh": (
            b'echo "BATTERY_WATCH_TEMPERATURE_STOP cutoff_millidegrees=$STOP_MILLIDEGREES"\n'
            b'        "$BB" poweroff -f\n        return 2',
            b'echo "BATTERY_WATCH_HOT_QUIESCENT cutoff_millidegrees=$STOP_MILLIDEGREES"\n'
            b'        return 1'),
        "scripts/thermal-watch.sh": (
            b'echo "THERMAL_WATCH_TEMPERATURE_STOP cutoff_millidegrees=$STOP_MILLIDEGREES"\n'
            b'        "$BB" poweroff -f\n        return 2',
            b'echo "THERMAL_WATCH_HOT_QUIESCENT cutoff_millidegrees=$STOP_MILLIDEGREES"\n'
            b'        return 1'),
        "scripts/lynx-health-supervisor.sh": (
            b'if [ "$failures" -ge 3 ]; then\n'
            b'                    echo LYNX_HEALTH_SAFE_POWEROFF >> "$STATE/events.log"\n'
            b'                    echo \'<2>LYNX_HEALTH_SAFE_POWEROFF\' > /dev/kmsg\n'
            b'                    "$BB" poweroff -f\n                    exit 2\n                fi',
            b'if [ "$failures" -eq 3 ]; then\n'
            b'                    echo LYNX_HEALTH_QUIESCENT_RESCUE_ACTIVE >> "$STATE/events.log"\n'
            b'                    echo \'<4>LYNX_HEALTH_QUIESCENT_RESCUE_ACTIVE\' > /dev/kmsg\n'
            b'                fi'),
        "scripts/thermal-cooling-watch.sh": (b'    elif [ "$value" -ge 45000 ]; then',
                                               b'    elif [ "$value" -ge 65000 ]; then'),
        "review/cpu-temperature-guard.sh": (b'[ "$value" -lt 50000 ]',
                                            b'[ "$value" -lt 65000 ]'),
    }
    policy_source = (PORT / "guard-policy-v55.sh").read_bytes()
    patched = []
    for member, data in members:
        if member.name in changes:
            old, new = changes[member.name]
            require(data is not None, f"missing nested script {member.name}")
            data = replace_once(data, old, new)
            if member.name == "scripts/thermal-watch.sh":
                data = replace_once(data, b"    check_once || exit $?\n",
                                    b"    check_once || true\n")
                data = replace_once(data, b"STOP_MILLIDEGREES=60000\n",
                                    b"STOP_MILLIDEGREES=65000\n")
                data = replace_once(data, b"STOP_MILLIDEGREES=65000\n",
                                    b'. /run/lynx/guard-policy-v55.sh\n')
                data = replace_once(data, b"check_once() {\n",
                                    b"check_once() {\n    lynx_guard_policy || true\n    STOP_MILLIDEGREES=$guard_thermal_stop\n")
            if member.name == "scripts/thermal-cooling-watch.sh":
                data = replace_once(data, b'    elif [ "$value" -le 40000 ]; then',
                                    b'    elif [ "$value" -le 60000 ]; then')
                data = replace_once(data, b'[ "$initial" -lt 40000 ]',
                                    b'[ "$initial" -lt 65000 ]')
                data = replace_once(data, b"base=/run/lynx/thermal-cooling-watch\n",
                                    b"base=/run/lynx/thermal-cooling-watch\n. /run/lynx/guard-policy-v55.sh\n")
                data = replace_once(data, b"    case \"$value\" in ''|*[!0-9]*) echo \"$previous\"; return;; esac\n",
                                    b"    lynx_guard_policy || true\n    case \"$value\" in ''|*[!0-9]*) echo \"$previous\"; return;; esac\n")
                data = replace_once(data, b'[ "$value" -ge 65000 ]',
                                    b'[ "$value" -ge "$guard_thermal_stop" ]')
                data = replace_once(data, b'[ "$value" -le 60000 ]',
                                    b'[ "$value" -le "$guard_cooling_release" ]')
                data = replace_once(
                    data,
                    b'# Modest RAM-only soft throttling. Existing temperature shutdown watchers stay on.',
                    b'# RAM-only soft throttling; thermal watchers remain quiescent and do not shut down.')
            if member.name == "review/cpu-temperature-guard.sh":
                data = replace_once(
                    data,
                    b'# 50C is a conservative test cutoff, not a validated battery safety threshold.',
                    b'# 65C CPU/SoC handoff guard; separate from the 60C battery-cell stop.')
                data = replace_once(data, b'    cpu_highest=0\n',
                                    b'    cpu_highest=0\n    cpu_hot=0\n')
                data = replace_once(data, b'IFS= read -r kind < "$p/type" || continue',
                                    b'IFS= read -r kind < "$p/type" || return 2')
                data = replace_once(data, b'IFS= read -r value < "$p/temp" || return 1',
                                    b'IFS= read -r value < "$p/temp" || return 2')
                data = replace_once(data, b"case \"$value\" in ''|*[!0-9]*) return 1 ;; esac",
                                    b"case \"$value\" in ''|*[!0-9]*) return 2 ;; esac")
                data = replace_once(data, b'[ "$value" -gt 0 ] && [ "$value" -lt 65000 ] || return 1',
                                    b'[ "$value" -gt 0 ] && [ "$value" -le 125000 ] || return 2\n'
                                    b'        [ "$value" -lt 65000 ] || cpu_hot=1')
                data = replace_once(data, b'[ "$soc_samples" = 1 ] && [ "$cpu_samples" -ge 2 ] || return 1',
                                    b'[ "$soc_samples" = 1 ] && [ "$cpu_samples" -ge 2 ] || return 2\n'
                                    b'    [ "$cpu_hot" = 0 ] || return 1')
            if member.name == "scripts/battery-watch.sh":
                # The V53 RAM watcher used 45 C. V55's battery-cell stop is
                # Tom's 60 C decision, matching the RAM health supervisor.
                data = replace_once(data, b"STOP_MILLIDEGREES=45000\n",
                                    b"STOP_MILLIDEGREES=60000\n")
                data = replace_once(data, b"STOP_MILLIDEGREES=60000\n",
                                    b'. /run/lynx/guard-policy-v55.sh\n')
                data = replace_once(data, b"check_once() {\n",
                                    b"check_once() {\n    lynx_guard_policy || true\n    STOP_MILLIDEGREES=$guard_battery_stop\n")
                data = replace_once(data, b'    [ "$?" -ne 2 ] || exit 2\n', b"")
            if member.name == "scripts/lynx-health-supervisor.sh":
                data = replace_once(data,
                                    b"# --once is read-only. --watch requests power-off after three consecutive\n"
                                    b"# invalid observations; the cooling watcher separately applies CPU limits.\n",
                                    b"# --once checks the handoff; --watch reports repeated failures while\n"
                                    b"# the cooling watcher holds CPU limits on invalid policy.\n")
                data = replace_once(data, b"STATE=$RUN/health-supervisor\n",
                                    b"STATE=$RUN/health-supervisor\n. /run/lynx/guard-policy-v55.sh\n")
                data = replace_once(data, b"health_once() {\n",
                                    b"health_once() {\n    lynx_guard_policy || true\n")
                data = replace_once(data, b'[ "$battery" -lt 45000 ]',
                                    b'[ "$battery" -lt 60000 ]')
                data = replace_once(data, b'[ "$battery" -lt 60000 ]',
                                    b'[ "$battery" -lt "$guard_battery_stop" ]')
                data = replace_once(data, b'[ "$value" -lt 60000 ]',
                                    b'[ "$value" -lt 75000 ]')
                data = replace_once(data, b'[ "$value" -lt 75000 ]',
                                    b'[ "$value" -lt "$guard_thermal_ceiling" ]')
                data = replace_once(data, b'[ "$maximum" -ge 45000 ]',
                                    b'[ "$maximum" -ge 65000 ]')
                data = replace_once(data, b'[ "$maximum" -ge 65000 ]',
                                    b'[ "$maximum" -ge "$guard_thermal_stop" ]')
                data = replace_once(data, b'[ "$capacity" -ge 5 ]',
                                    b'[ "$capacity" -ge "$guard_battery_low" ]')
        patched.append((member, data))
    require({member.name for member, _ in patched if member.name in changes} == set(changes),
            "nested health script set changed")
    manifest_member = next(m for m, _ in patched if m.name == "manifest.json")
    manifest = json.loads(next(data for m, data in patched if m.name == "manifest.json"))
    require("scripts/guard-policy-v55.sh" not in manifest["files"], "policy already exists")
    policy_member = tarfile.TarInfo("scripts/guard-policy-v55.sh")
    policy_member.mode = 0o700
    policy_member.uid = policy_member.gid = 0
    patched.append((policy_member, policy_source))
    manifest["files"][policy_member.name] = {"bytes": len(policy_source), "sha256": sha(policy_source)}
    for member, data in patched:
        if member.name in changes:
            manifest["files"][member.name] = {"bytes": len(data), "sha256": sha(data)}
    patched = [(m, (json.dumps(manifest, indent=2) + "\n").encode()
                if m is manifest_member else data) for m, data in patched]
    output = io.BytesIO()
    with gzip.GzipFile(fileobj=output, mode="wb", filename="", mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode="w|") as target:
            for member, data in patched:
                member.size = len(data) if data is not None else 0
                target.addfile(member, io.BytesIO(data) if data is not None else None)
    return output.getvalue()


def main() -> None:
    os.umask(0o077)
    require(not OUT.exists(), "refuse to overwrite existing V55 artifact")
    parent = PARENT.read_bytes()
    require(len(parent) == 67_108_864 and sha(parent) == PARENT_SHA,
            "exact live V53 parent absent or altered")
    recipe = json.loads((PORT / "known-good-v19/recipe.json").read_text())
    offset, coverage = recipe["payload_offset"], recipe["coverage_bytes"]
    boot = read_boot_v4(parent)
    primary = read_newc(decompress(boot["ramdisk"]))
    old_primary = {name: dict(entry) for name, entry in primary.items()}
    old_size = int(primary["etc/lynx/payload-bytes"]["data"].strip())
    old_payload = parent[offset:offset + old_size]
    require(sha(old_payload) == primary["etc/lynx/payload-sha256"]["data"].strip().decode(),
            "parent supplement checksum mismatch")
    supplement = read_newc(gzip.decompress(old_payload))
    old_supplement = {name: dict(entry) for name, entry in supplement.items()}
    for (where, name), digest in EXPECTED.items():
        entries = primary if where == "primary" else supplement
        require(sha(entries[name]["data"]) == digest, f"unexpected parent {where}/{name}")

    primary["init"]["data"] = patch_init(primary["init"]["data"])
    primary["bin/boot-proof-reboot"]["data"] = (
        b"#!/bin/sh\n# V55: old automatic reboot helper is deliberately inert.\n"
        b"printf '<4>LYNX_BOOT_PROOF: LEGACY_REBOOT_HELPER_REFUSED; RESCUE_ACTIVE\\n' > /dev/kmsg\n"
        b"exit 1\n"
    )
    supplement["etc/lynx/persistent-openrc-handoff.sh"]["data"] = (
        PORT / "persistent-openrc-handoff-v55.sh").read_bytes()
    wifi = supplement["etc/lynx/wifi-runtime.sh"]["data"]
    wifi = replace_once(
        wifi,
        b"    log 'REQUESTING_ONE_SUPPORTED_BOOTLOADER_REBOOT'\n"
        b"    /bin/boot-proof-reboot\n"
        b"    log 'REBOOT_RETURNED; NO_RETRY'\n",
        b"    log 'WIFI_PROBE_FAILED; BUSYBOX_RESCUE_ACTIVE'\n",
    )
    supplement["etc/lynx/wifi-runtime.sh"]["data"] = wifi
    health = supplement["etc/lynx/autonomous-health-local-handoff.sh"]["data"]
    health = replace_once(
        health,
        b"            log 'LOCAL_HEALTH_BOOT_CHILD_DEADLINE; POWER_OFF_REQUESTED'\n"
        b"            $BB poweroff -f\n",
        b"            log 'LOCAL_HEALTH_BOOT_CHILD_DEADLINE; BUSYBOX_RESCUE_ACTIVE'\n",
    )
    health = replace_once(
        health,
        b"""        [ "$local_now" -lt "$((local_started+190))" ] || {
            log 'LOCAL_HEALTH_BOOT_CHILD_DEADLINE; BUSYBOX_RESCUE_ACTIVE'
            return 1
        }
""",
        b"""        if [ "$local_now" -ge "$((local_started+190))" ]; then
            # The child may wait for valid warm sensors to cool. A fresh
            # heartbeat extends its budget; a hung child still times out.
            local_wait=''
            [ -r /run/lynx/health-bootstrap/thermal-wait ] &&
                IFS= read -r local_wait < /run/lynx/health-bootstrap/thermal-wait || true
            case "$local_wait" in ''|*[!0-9]*) local_wait=0;; esac
            if [ "$local_now" -ge "$local_wait" ] &&
               [ "$((local_now-local_wait))" -le 20 ]; then
                local_started=$local_now
            else
                log 'LOCAL_HEALTH_BOOT_CHILD_DEADLINE; BUSYBOX_RESCUE_ACTIVE'
                return 1
            fi
        fi
""",
    )
    health = replace_once(
        health,
        b"    $BB sh /run/lynx/lynx-health-supervisor.sh --once || return 1\n",
        b"""    local_ok=0 local_invalid=0
    while :; do
        if $BB sh /run/lynx/lynx-health-supervisor.sh --once > /run/lynx/local-supervisor-once.log 2>&1 </dev/null; then
            local_invalid=0
            local_ok=$((local_ok+1))
            [ "$local_ok" -ge 5 ] && break
            $BB sleep 1
        else
            local_ok=0
            local_invalid=$((local_invalid+1))
            if [ "$local_invalid" -le 30 ] || [ "$((local_invalid % 6))" -eq 0 ]; then
                log "LOCAL_HEALTH_SUPERVISOR_RETRY invalid=$local_invalid"
            fi
            if [ "$local_invalid" -le 30 ]; then $BB sleep 1; else $BB sleep 10; fi
        fi
    done
""",
    )
    supplement["etc/lynx/autonomous-health-local-handoff.sh"]["data"] = health
    supplement["usr/libexec/lynx/autonomous-health-start.sh"]["data"] = (
        patch_health_start(supplement["usr/libexec/lynx/autonomous-health-start.sh"]["data"]))
    health_archive = patch_health_inputs(supplement["usr/share/lynx/health-inputs.tar.gz"]["data"])
    supplement["usr/share/lynx/health-inputs.tar.gz"]["data"] = health_archive
    supplement["usr/share/lynx/health-inputs.sha256"]["data"] = (sha(health_archive) + "\n").encode()
    with tarfile.open(fileobj=io.BytesIO(health_archive), mode="r:gz") as check:
        watcher_shas = {
            name: sha(check.extractfile(name).read())
            for name in ("scripts/thermal-watch.sh", "scripts/battery-watch.sh",
                         "scripts/thermal-cooling-watch.sh")
        }
    supplement["etc/lynx/openrc-handoff-guard.sh"]["data"] = patch_openrc_handoff_guard(
        supplement["etc/lynx/openrc-handoff-guard.sh"]["data"], watcher_shas)
    require(b"sha256sum" not in supplement["etc/lynx/persistent-openrc-handoff.sh"]["data"],
            "handoff still pins Alpine content")
    for entries in (primary, supplement):
        for name, entry in entries.items():
            data = entry["data"]
            if b"\0" not in data and len(data) < 1_000_000:
                require(all(term not in data for term in
                            (b"poweroff -f", b"/bin/boot-proof-reboot",
                             b"reboot -f", b"/sbin/reboot")),
                        f"automatic power path remains in {name}")
    broad_scan_members("primary", {n: e["data"] for n, e in primary.items()})
    broad_scan_members("supplement", {n: e["data"] for n, e in supplement.items()})
    with tarfile.open(fileobj=io.BytesIO(health_archive), mode="r:gz") as check:
        nested = {}
        for member in check.getmembers():
            if not member.isfile():
                continue
            data = check.extractfile(member).read()
            if member.name.startswith("scripts/"):
                require(b"poweroff -f" not in data and b"boot-proof-reboot" not in data,
                        f"automatic power path remains in nested {member.name}")
            nested[member.name] = data
    broad_scan_members("nested health-inputs", nested)

    payload = gzip.compress(decompress(stage.packed(supplement)), compresslevel=9, mtime=0)
    require(offset + max(old_size, len(payload)) < len(parent) - 4096,
            "new supplement exceeds reserved space")
    primary["etc/lynx/payload-bytes"]["data"] = (str(len(payload)) + "\n").encode()
    primary["etc/lynx/payload-sha256"]["data"] = (sha(payload) + "\n").encode()
    ramdisk = stage.packed(primary)
    header = bytearray(parent[:1584])
    struct.pack_into("<I", header, 12, len(ramdisk))
    align = lambda n: (n + 4095) // 4096 * 4096
    loaded = (bytes(header).ljust(4096, b"\0") +
              boot["kernel"].ljust(align(len(boot["kernel"])), b"\0") +
              ramdisk.ljust(align(len(ramdisk)), b"\0"))
    require(len(loaded) <= coverage, "primary overlaps preserved tail")
    image = bytearray(loaded.ljust(coverage, b"\0") + parent[coverage:])
    image[offset:offset + max(old_size, len(payload))] = payload.ljust(
        max(old_size, len(payload)), b"\0")
    image = bytes(image)
    reread = read_boot_v4(image)
    reread_primary = read_newc(decompress(reread["ramdisk"]))
    reread_size = int(reread_primary["etc/lynx/payload-bytes"]["data"].strip())
    reread_supplement = read_newc(gzip.decompress(image[offset:offset + reread_size]))
    changed_primary = {name for name in primary if primary[name] != old_primary[name]}
    changed_supplement = {name for name in supplement if supplement[name] != old_supplement[name]}
    require(reread["kernel"] == boot["kernel"] and reread["cmdline"] == boot["cmdline"]
            and reread_primary == primary and reread_supplement == supplement
            and set(primary) == set(old_primary) and set(supplement) == set(old_supplement)
            and changed_primary == {"init", "bin/boot-proof-reboot", "etc/lynx/payload-bytes", "etc/lynx/payload-sha256"}
            and changed_supplement == {"etc/lynx/openrc-handoff-guard.sh",
                                       "etc/lynx/persistent-openrc-handoff.sh",
                                       "etc/lynx/wifi-runtime.sh",
                                       "etc/lynx/autonomous-health-local-handoff.sh",
                                       "usr/libexec/lynx/autonomous-health-start.sh",
                                       "usr/share/lynx/health-inputs.tar.gz",
                                       "usr/share/lynx/health-inputs.sha256"}
            and image[offset + max(old_size, len(payload)):] ==
            parent[offset + max(old_size, len(payload)):],
            "V55 roundtrip or change-scope check failed")
    verify_handoff_guard_pins(
        reread_supplement["etc/lynx/openrc-handoff-guard.sh"]["data"],
        reread_supplement["usr/share/lynx/health-inputs.tar.gz"]["data"],
    )
    OUT.mkdir(mode=0o700)
    target = OUT / "nord3-principle10-v55w-untested.img"
    target.write_bytes(image)
    target.chmod(0o600)
    report = {
        "state": "offline-v55w-candidate-built-unflashed",
        "parent_v53_sha256": PARENT_SHA, "image_sha256": sha(image),
        "kernel_sha256": sha(boot["kernel"]), "image_bytes": len(image),
        "changed_primary_members": sorted(changed_primary),
        "changed_supplement_members": sorted(changed_supplement),
        "phone_contacted": False, "flash_performed": False,
    }
    (OUT / "build-result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"image": str(target), "sha256": report["image_sha256"]}))


if __name__ == "__main__":
    main()
