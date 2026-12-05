#!/usr/bin/env python3
"""Usage: backup_slot_companions.py [OUTDIR]. B2: read-only raw copies of Lynx slot-companion partitions, second-read hash check."""
import hashlib, json, subprocess, sys, time, os
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, "/noobia/lynx/tools")
from lynx_wifi_v19_contact import ssh_command
IP = "192.168.100.107"
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "/noobia/lynx/backups/slot-companions-" + datetime.now().strftime("%Y%m%d-%H%M"))
NAMES = """boot vendor_boot init_boot dtbo vbmeta vbmeta_system vbmeta_vendor lk tee gz md1img cdt_engineering logo audio_dsp ccu apusys mvpu_algo
spmfw scp sspm mcupm dpm pi_img vcp gpueb connsys_bt connsys_wifi mcf_ota""".split()
SINGLE = "misc para seccfg frp proinfo oplus_custom".split()
def ssh(cmd, **kw):
    c = ssh_command(IP, cmd); c[1:1] = ["-p", "2222"]
    return subprocess.run(c, **kw)
def main():
    OUT.mkdir(mode=0o700)  # refuses an existing folder
    m = ssh('for u in /sys/class/block/sd*/uevent; do n=$(sed -n "s/^PARTNAME=//p" $u); d=${u%/uevent}; echo "$n ${d##*/} $(( $(cat ${d}/size)*512 ))"; done',
            capture_output=True, text=True, timeout=30).stdout.split("\n")
    parts = {l.split()[0]: (l.split()[1], int(l.split()[2])) for l in m if len(l.split()) == 3}
    want = [f"{n}_{s}" for n in NAMES for s in "ab"] + SINGLE
    boot_id = ssh("cat /proc/sys/kernel/random/boot_id", capture_output=True, text=True, timeout=20).stdout.strip()
    manifest = {"created_utc": datetime.now(timezone.utc).isoformat(), "source_boot_id": boot_id,
                "why": "Gate B2 (LYNX-FINAL-BOOT-REQUIREMENTS): slot companions, read-only", "parts": []}
    for name in want:
        if name not in parts: manifest["parts"].append({"label": name, "absent": True}); continue
        dev, size = parts[name]
        img = OUT / f"{name}.img"; h = hashlib.sha256(); n = 0
        fd = os.open(img, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        c = ssh_command(IP, f"nice -n 19 dd if=/dev/{dev} bs=1M 2>/dev/null"); c[1:1] = ["-p", "2222"]
        p = subprocess.Popen(c, stdout=subprocess.PIPE)
        while chunk := p.stdout.read(1 << 20):
            os.write(fd, chunk); h.update(chunk); n += len(chunk)
        p.wait(); os.fsync(fd); os.close(fd)
        remote = ssh(f"nice -n 19 sha256sum /dev/{dev}", capture_output=True, text=True, timeout=300).stdout.split()[:1]
        ok = n == size and remote == [h.hexdigest()]
        manifest["parts"].append({"label": name, "device": f"/dev/{dev}", "bytes": n, "sha256": h.hexdigest(),
                                  "image": img.name, "source_sha256_match": ok})
        print(name, dev, n, h.hexdigest()[:8], "OK" if ok else "MISMATCH", flush=True)
    mp = OUT / "slot-companions.json"
    mp.write_text(json.dumps(manifest, indent=1)); os.chmod(mp, 0o600)
    bad = [p["label"] for p in manifest["parts"] if not p.get("absent") and not p["source_sha256_match"]]
    print("DONE bad=", bad)
main()
