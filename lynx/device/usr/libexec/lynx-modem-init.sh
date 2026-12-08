#!/bin/sh
set -e
echo 'Starting Lynx modem initialization...'

if ! grep -q ccci_fsm_scp /proc/modules; then
    insmod /var/lib/noobia/modules/ccci_fsm_scp.ko
    echo 'Loaded ccci_fsm_scp'
fi

sib_addr=$(grep -w sib_info /proc/kallsyms | head -n1 | awk '{print "0x"$1}')
smem_addr=$(grep -w smem_amms_pos_size /proc/kallsyms | head -n1 | awk '{print "0x"$1}')

if [ -n "$sib_addr" ] && [ -n "$smem_addr" ]; then
    echo "Found sib_info=$sib_addr smem_amms_pos_size=$smem_addr"
    if ! grep -q lynx_amms_fix /proc/modules; then
        insmod /var/lib/noobia/modules/lynx_amms_fix.ko sib_info_addr="$sib_addr" smem_amms_pos_size_addr="$smem_addr"
        echo 'Loaded lynx_amms_fix'
    fi
fi

python3 - << 'EOF'
import fcntl, os, time, ctypes

libc = ctypes.CDLL(None)
libc.prctl(15, b'ccci_mdinit', 0, 0, 0)

CCCI_IOC_DO_STOP_MD = 0x430c
CCCI_IOC_DO_START_MD = 0x430d

try:
    fd = os.open('/dev/ccci_ioctl0', os.O_RDWR)
    try:
        fcntl.ioctl(fd, CCCI_IOC_DO_STOP_MD, 0)
    except Exception:
        pass
    time.sleep(1.0)
    try:
        fcntl.ioctl(fd, CCCI_IOC_DO_START_MD, 0)
        print('MD1 start IOCTL triggered successfully')
    except Exception as e:
        print('MD1 start IOCTL error:', e)
    os.close(fd)
except Exception as e:
    print('Cannot open /dev/ccci_ioctl0:', e)
EOF
