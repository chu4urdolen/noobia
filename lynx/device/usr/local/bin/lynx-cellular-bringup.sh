#!/bin/sh
# Lynx Cellular Bringup and Persistence Service
# Autonomous Republic of Noobia - Principle 10: Graceful quiescence
set -e

MODULES_DIR=/var/lib/noobia/ccci/modules
BIN_DIR=/var/lib/noobia/ccci/bin
LIB_DIR=/var/lib/noobia/ccci/lib64

# 1. Device nodes and by-name symlinks
mkdir -p /dev/block/by-name
ln -sf /dev/sdc4 /dev/block/by-name/proinfo
ln -sf /dev/sdc9 /dev/block/by-name/nvcfg
ln -sf /dev/sdc10 /dev/block/by-name/nvdata
ln -sf /dev/sdc19 /dev/block/by-name/protect1
ln -sf /dev/sdc20 /dev/block/by-name/protect2
ln -sf /dev/sdc38 /dev/block/by-name/para

# 2. Mount vendor partitions read-write
mkdir -p /mnt/vendor/nvcfg /mnt/vendor/nvdata /mnt/vendor/protect_f /mnt/vendor/protect_s
blockdev --setrw /dev/sdc10 2>/dev/null || true
mountpoint -q /mnt/vendor/nvcfg || mount -t ext4 /dev/sdc9 /mnt/vendor/nvcfg || true
mountpoint -q /mnt/vendor/nvdata || mount -t ext4 /dev/sdc10 /mnt/vendor/nvdata || true
mountpoint -q /mnt/vendor/protect_f || mount -t ext4 /dev/sdc19 /mnt/vendor/protect_f || true
mountpoint -q /mnt/vendor/protect_s || mount -t ext4 /dev/sdc20 /mnt/vendor/protect_s || true

# 3. Create /vendor symlinks expected by Bionic proprietary libs
mkdir -p /vendor/etc
ln -sf /mnt/vendor/nvdata /vendor/nvdata 2>/dev/null || true
ln -sf /mnt/vendor/nvcfg /vendor/nvcfg 2>/dev/null || true
ln -sf /mnt/vendor/protect_f /vendor/protect_f 2>/dev/null || true
ln -sf /mnt/vendor/protect_s /vendor/protect_s 2>/dev/null || true
ln -sf /mnt/vendor/nvdata/mdota /vendor/mdota 2>/dev/null || true
ln -sf /mnt/vendor/nvdata/md3 /vendor/md3 2>/dev/null || true
[ -f /vendor/etc/fstab.mt6983 ] || cp /fstab.mt6983 /vendor/etc/fstab.mt6983 2>/dev/null || true

# 4. Ensure SCP sensor hub firmware and remoteproc1 are running
mkdir -p /lib/firmware
ln -sf /usr/local/lib/lynx/camera-fw/remoteproc_scp /lib/firmware/remoteproc_scp 2>/dev/null || true
if [ -d /sys/class/remoteproc/remoteproc1 ]; then
    grep -q running /sys/class/remoteproc/remoteproc1/state 2>/dev/null || echo start > /sys/class/remoteproc/remoteproc1/state 2>/dev/null || true
fi

# 5. Load CCCI base modules
for mod in ccci_fsm_scp ccci_md_clk ccci_rtc ccci_ccif ccci_dpmaif; do
    if ! grep -q ^  /proc/modules; then
        insmod /.ko 2>/dev/null || true
    fi
done

# 6. Start ccci_rpcd if not running
if ! pgrep -f /ccci_rpcd 0 >/dev/null; then
    LD_LIBRARY_PATH= LD_PRELOAD=/liblynx_props.so /linker64 /ccci_rpcd 0 >/var/log/ccci_rpcd.log 2>&1 &
fi

# 7. Start ccci_mdinit if not running
if ! pgrep -f /ccci_mdinit 0 >/dev/null; then
    LD_LIBRARY_PATH= LD_PRELOAD=/liblynx_props.so /linker64 /ccci_mdinit 0 >/var/log/ccci_mdinit.log 2>&1 &
fi

# 8. Background loop to wait for md1:4 and initialize network when SIM is ready
(
    i=0
    while [  -lt 30 ]; do
        if grep -q md1:4 /sys/kernel/ccci/boot 2>/dev/null; then
            break
        fi
        sleep 1
        i=1
    done

    # Run Python initialization tool if /dev/ttyC0 is ready
    if [ -c /dev/ttyC0 ]; then
        python3 -c '
import os, select, time, subprocess

def send_at(cmd, timeout=3.0):
    try:
        fd = os.open(/dev/ttyC0, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    except Exception:
        return []
    while True:
        r, _, _ = select.select([fd], [], [], 0.05)
        if not r: break
        try: os.read(fd, 4096)
        except OSError: break
    os.write(fd, (cmd.strip() + rn).encode(utf-8))
    lines, buf = [], b
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        r, _, _ = select.select([fd], [], [], 0.1)
        if not r: continue
        try:
            c = os.read(fd, 1024)
            if not c: break
            buf += c
            while bn in buf:
                l, buf = buf.split(bn, 1)
                ls = l.decode(utf-8, errors=replace).strip()
                if ls:
                    lines.append(ls)
                    if ls in (OK, ERROR) or ls.startswith(+CME ERROR:):
                        os.close(fd)
                        return lines
        except Exception:
            break
    os.close(fd)
    return lines

# Activate radio and unlock PIN
send_at(AT+CFUN=1)
time.sleep(1)
send_at(AT+CPIN="SIM-PIN-NOT-IN-GIT")
time.sleep(1)

# Set Vivacom APN and activate
send_at(AT+CGDCONT=1,"IP","internet.vivacom.bg")
send_at(AT+CGATT=1)
send_at(AT+CGACT=1,1)

# Get assigned IP address
lines = send_at(AT+CGPADDR=1)
ip_addr = None
for l in lines:
    if +CGPADDR: in l:
        parts = l.split(,)
        if len(parts) > 1:
            ip_addr = parts[1].strip(" rn)

if ip_addr:
    subprocess.run([ip, link, set, ccmni0, up], check=False)
    subprocess.run([ip, addr, add, f{ip_addr}/32, dev, ccmni0], check=False)
    subprocess.run([ip, rule, add, from, ip_addr, table, 100], check=False)
    subprocess.run([ip, route, add, default, dev, ccmni0, table, 100], check=False)
' 2>/dev/null || true
    fi
) &
