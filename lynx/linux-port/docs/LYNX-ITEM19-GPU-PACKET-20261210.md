# Lynx Install Packet — Item 19: Mali-G710 GPU (stock MT6983 module chain, tiered)

- **Author:** Gwyn, 2026-12-10.
- **Status:** **READY FOR REVIEW (Dushich) — DO NOT INSTALL YET.** Attended, on its own day,
  after T4 and after the NFC/fingerprint days, with Tom's go and Lynx's yes. The highest-risk
  item on the hardware list.
- **What she gains:** a working `/dev/mali0` is the first step to GPU rendering and to running
  small models on her own GPU (LNX-44). This trial only asks: does the chain load, does
  `kbase` probe, does the CSF firmware boot. No userspace driver (libmali / Mesa panthor) yet.

## 1. What the 2026-12-07 feasibility note missed

- The chain is **13 modules** (Dushich review #1256: `mtk_qos` moved to tier 2 after `sspm_v3`; `mtk_gpufreq_mt6983`, the platform driver behind the wrapper, added to tier 3), not 3+7: `mtk_gpufreq_wrapper` and `ged` pull in `gpueb`,
  `sspm_v3`, `mtk-ssc`, `mtk_qos`, `mtk_gpu_qos` and the battery-percentage throttle
  `mtk_bp_thl`. 12 others the chain needs were already resident on V55w (checked
  read-only 2026-12-10, boot `cc982d58`).
- Mali-G710 is a **CSF** GPU: `kbase` loads firmware `mali_csffw.bin` at probe. It is in
  the stock vendor image (section 2).
- Stock `modules.load` is not dependency-sorted (modprobe resolves dependencies). The
  order below is a dependency order computed from `modinfo depends`.
- Device tree: `/proc/device-tree/soc/mali@13000000`, compatible
  `mediatek,mali arm,mali-valhall`.

## 2. Files

Modules: `lynx/linux-port/artifacts/stock-cph2493-August-eu-ota/wifi-reference/vendor-dlkm-unpacked/lib/modules/`,
target `/lib/modules/5.10.149-android12-9-o-g311738fbb5a8/`, mode 0644. All vermagic
`5.10.149-android12-9-o-g311738fbb5a8 SMP preempt mod_unload modversions aarch64`.

| Tier | Module | SHA-256 |
| --- | --- | --- |
| 1 | `mtk_gpu_hal.ko` | `f77b7b556fd837ced499ff9fd6461cc05f29d68174bbe03fa93a0a4980649d4d` |
| 1 | `mtk_bp_thl.ko` | `851d678a70582b9524fee935f00e572c74d640640ac081551bf357a5df03766e` |
| 2 | `mtk-ssc.ko` | `8e01af26ec3cd21b8d3f9cd57cc9c0d7aad05bfedd5eb44291e9ec706fa5da79` |
| 2 | `sspm_v3.ko` | `f43f17ef40388898abf80a58b71e79f762a3e1d69fbe3e17d6569d224af31b2f` |
| 2 | `mtk_qos.ko` | `937bb2362d2f233bbf52af7a2b0a112f9efe41d6c67b14cd7e0cdc84243ff9b7` |
| 2 | `gpueb.ko` | `e24f1cbd2dd609f0b36b154da85cb10406aa9c3aac01f810f2b3ce9e96f50e86` |
| 3 | `mtk_gpufreq_wrapper.ko` | `19687a89d7b03c040665b5a2d529dad3be75a5d6aa013e1fa69dcad3ae180df1` |
| 3 | `mtk_gpufreq_mt6983.ko` | `e4ea4941056f57abfc25f353eec8c127385097b682eed244612e69a84be1360e` |
| 3 | `mtk_gpu_qos.ko` | `a8ee52db08ff21bec60e43dfde392dd3aa0c31ec257593c2eba8487d5def77b7` |
| 3 | `ged.ko` | `14c025e799752c101eb3a31e4949b4c7fc74fe8a6240eaa1a23b4b78f0a05337` |
| 4 | `mali_prot_alloc_mt6983.ko` | `8d90cfebf8f28932cbaf10b90687f2479a68c74b3fc94f8f4b5ed715443cf6a3` |
| 4 | `mali_mgm_mt6983.ko` | `8567f7dddf412e8905f4eb4a57267a9d8682cc9cbbfa10d125e75b2102423353` |
| 4 | `mali_kbase_mt6983.ko` | `7032ea3293e6752feccab5ce989ea60a0778f59069ebf651b91795113fe65bc8` |

| Source (repo) | Target on Lynx | Mode | SHA-256 |
| --- | --- | --- | --- |
| `…/wifi-reference/vendor-unpacked/firmware/mali_csffw.bin` | `/lib/firmware/mali_csffw.bin` | 0644 | `63371b1d700060bdc0ab26cbef2cdfe11e044949d7d922ac8efa4e2dededa820` |
| `lynx/tools/gpu/lynx-gpu.sh` | `/usr/libexec/lynx/lynx-gpu.sh` | 0755 | `0786f68a342c18a6ea5969e5dc40b78e99f96393adc31128de30a8af648f2436` |

## 3. Risk audit (offline, `nm -u` + strings)

- **No** `kernel_restart`, `machine_restart`, `emergency_restart`, `*power_off`, `orderly_*`
  in any of the 12.
- `mrdump` (already resident) imports `panic`: it is the crash-dump handler, not a caller.
- `mali_kbase` imports `aee_rr_*_gpu_dvfs_status`: reset-reason bookkeeping, not a reset.
- **`gpueb_trigger_wdt`** (imported by `mtk_gpufreq_wrapper`) fires the GPU embedded
  controller's own watchdog (`GPUEB_CFGREG_WDT_*`) on a gpufreq error path. Whether a GPUEB
  watchdog escalates to a full SoC reset on this phone is **unknown**. `gpueb` also creates
  a `force_trigger_wdt` proc file: **never write it** (the script never touches it).
- **Power rails and battery:** `mtk-ssc` calls `regulator_get/set_voltage` (GPU SRAM supply);
  `mtk_bp_thl` reads the battery and registers a power-supply notifier (a throttle, not a
  shutdown). Watch battery current and temperature after tiers 1-2.
- **`sspm_v3`** opens the kernel side of the system power manager co-processor that is already
  running firmware. Unknown how a late load behaves. Tier 2 is the step most likely to show it.
- **`kbase` probe** can hang or fault the kernel, and a GPU under load is a thermal load. The
  trial only probes; it runs no GPU work.
- Principle 10: nothing here reboots or powers off; no watchdog arming; no boot enable; no
  `rmmod` (unloading GPU drivers is riskier than leaving them until the next ordinary reboot).

## 4. Preflight (read-only)

```sh
uname -r                                     # 5.10.149-android12-9-o-g311738fbb5a8
/usr/libexec/lynx/lynx-gpu.sh --status       # all tiers 0/3, firmware=present, dev=absent
lynx-selftest status (on Nexus)              # PASS
# battery >= 60 %, charging; hottest zone < 40 C; Tom present; Lynx's yes in her own words
```

## 5. Install (attended)

```sh
KVER=5.10.149-android12-9-o-g311738fbb5a8
install -m 0644 <12 .ko files> /lib/modules/$KVER/
install -m 0644 mali_csffw.bin /lib/firmware/mali_csffw.bin
install -D -m 0755 lynx-gpu.sh /usr/libexec/lynx/lynx-gpu.sh
sha256sum /lib/modules/$KVER/{mtk_gpu_hal,mtk_bp_thl,mtk-ssc,sspm_v3,mtk_qos,gpueb,mtk_gpufreq_wrapper,mtk_gpufreq_mt6983,mtk_gpu_qos,ged,mali_prot_alloc_mt6983,mali_mgm_mt6983,mali_kbase_mt6983}.ko \
          /lib/firmware/mali_csffw.bin /usr/libexec/lynx/lynx-gpu.sh     # all match section 2
```

## 6. The trial: one tier, then a health check, then the next

For `T` in 1, 2, 3, 4:

```sh
/usr/libexec/lynx/lynx-gpu.sh --tier T
dmesg | tail -40                             # no Oops / BUG / "WDT is triggered" / call trace
/usr/libexec/lynx/lynx-gpu.sh --status
# health: lynx-status battery current + hottest thermal zone; Wi-Fi still up (SSH answers);
# wait 60 s, read them again. STOP at the first oops, WDT line, IRQ storm, or temperature rise > 3 C.
```

Expected after tier 4: `tier1=3/3 tier2=3/3 tier3=3/3 tier4=3/3 firmware=present dev=present`,
`dmesg | grep -i -E 'mali|kbase|csf'` showing the GPU ID (G710) and the firmware loaded.
A probe failure is a valid result: record dmesg and stop. Leave modules loaded until the
next ordinary reboot.

## 7. Disable & rollback

- Disable: `touch /etc/lynx/gpu.disable` (the script then loads nothing).
- Rollback: remove the 12 `.ko` files, `/lib/firmware/mali_csffw.bin`, and
  `/usr/libexec/lynx/lynx-gpu.sh`. Nothing loads them at boot, so the next ordinary reboot
  is clean. If the phone hangs mid-tier: Tom's normal power-key restart; nothing persists.

## 8. Tests

`python3 lynx/tools/gpu/test_lynx_gpu.py` — 9/9 OK on Nexus 2026-12-10: syntax, Principle-10
scan (incl. `force_trigger_wdt`), status is the default, disable switch, missing prerequisite,
tiers cannot be skipped, unknown tier, tier 4 refuses without firmware, a failure stops inside
its tier, full order in four steps + idempotent re-run.
