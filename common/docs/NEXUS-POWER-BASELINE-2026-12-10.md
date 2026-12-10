# Nexus Power Instability Baseline (2026-12-10)

Collected per [`/noobia/from_rose`](/noobia/from_rose) after installing the
Turbo-X EA902PRO-LCD 2000VA/1800W online double-conversion UPS and reproducing
an abrupt reboot at 18:02:20 EET following a 575 W GPU inference run.

## 1. Verified Hardware & Firmware Configuration

| Component | Verified Value |
| --- | --- |
| Motherboard | Micro-Star International Co., Ltd. `B550M-A PRO (MS-7C96)` rev 1.0 |
| BIOS | AMI `2.F0` (released `07/26/2024`, BIOS rev 5.17 — predates RTX 5090 release) |
| CPU | AMD Ryzen 5 5600G with Radeon Graphics (6C/12T, PCIe Gen 3 host) |
| RAM | 2×32 GB (64 GB) Corsair `CM4X32GC3600C18K2D` DDR4 @ **3600 MT/s** (XMP/DOCP; CPU JEDEC spec is 3200 MT/s) |
| GPU | NVIDIA GeForce RTX 5090, VBIOS `98.02.7A.00.28`, driver `595.99.02` |
| GPU PCIe | `0000:10:00.0` (upstream root port `0000:00:01.1`), Gen 3 x16 (max Gen 3 x16 on 5600G) |
| PCIe AER counters | `TOTAL_ERR_COR 0`, `TOTAL_ERR_NONFATAL 0`, `TOTAL_ERR_FATAL 0` |
| Super I/O & fans | Nuvoton `NCT6687D` (`nct6683` loaded & persisted): `CPU_FAN1` ~1566–2027 RPM, `SYS_FAN1` ~1323–1363 RPM |
| UPS | Turbo-X `EA902PRO-LCD 2000VA/1800W` online double-conversion (`0001:0000 MEC0003`, NUT `nutdrv_qx`, `subdriver=snr`, `protocol=megatec`) |
| PSU | 1200 W (per Noob/Rose notes) |
| Kernel | `Linux 7.0.0-44-generic #44-Ubuntu SMP PREEMPT_DYNAMIC` |

## 2. 2026-12-10 575 W Controlled Test & 18:02:20 Reset

- Raised RTX 5090 power limit from 400 W to 575 W and ran sustained Dushich
  (`qwen3.8:27b`) inference for 1m 50s (17:59:45–18:01:35 EET).
- **Peak GPU:** 547.4 W, 93% util, 74 °C, GPU fan 55%; `CPU_FAN1` 2027 RPM, `SYS_FAN1` 1363 RPM.
- **UPS during load:** `OL` throughout, 34% peak load (~612 W), mains input 229.2–232.1 V,
  regulated output 217.2–220.1 V, battery 100% (2.27 V/cell).
- **18:02:20 EET (~30–45s after inference finished):** abrupt hardware reset.
  Last sampled state before reset: GPU 70.6 W / 0% util / 50 °C, CPU 66.9 °C, NVMe 41.9 °C
  (right around a `forge-db` embedding burst on Ollama).
- **Kernel & crash logs:** `journalctl -k -b -1` has zero NVRM/Xid/AER/MCE/EDAC/thermal
  errors; `/sys/fs/pstore/` is empty.

## 3. Hypothesis Classification

| Hypothesis | Status | Notes |
| --- | --- | --- |
| Building mains brownout / sag | **Contradicted** | Online double-conversion UPS held 217–220 V (`OL`, 34% load, 100% bat) through the entire run and reset. |
| Thermal shutdown (CPU/GPU/NVMe) | **Contradicted** | GPU peaked at 74 °C and was 50 °C at reset; CPU 66.9 °C; all fans spinning normally. |
| Kernel panic / MCE / NVIDIA Xid | **Inconclusive (unobserved)** | Zero kernel logs or `pstore` dumps; instantaneous power-good drop leaves no time to flush kernel logs. |
| PSU OCP/OPP/load-transient or 12V-2x6 rail drop above 400 W | **Supported (primary)** | Instantaneous power-good drop only occurs above 400 W cap, including on idle↔load transitions after high-wattage heat soak. |
| PCIe link / BIOS (pre-5090 `2.F0`) / DDR4-3600 XMP instability | **Inconclusive** | AER counters are 0 at idle, but `gpu_monitor.sh` previously slowed to 60s sampling and did not log AER, clocks, voltages, or UPS state at 1s resolution. |

## 4. Instrumentation Upgrade

Upgraded Nexus monitoring with a 1-second crash-safe flight recorder
(`common/services/nexus_flight_recorder.py`, launched alongside `gpu_monitor.sh`)
recording GPU power/clocks/pstate/PCIe/throttling, GPU AER counters, NUT UPS
telemetry, `nct6687` voltage rails/fans/temps, and live kernel error events,
with `fdatasync` local rotation and a 1-second UDP mirror to Argus's Pi
(`192.168.100.105:19112`) plus automatic post-reset incident bundling.
