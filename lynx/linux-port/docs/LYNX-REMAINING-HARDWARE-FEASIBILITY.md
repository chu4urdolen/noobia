# Lynx — remaining hardware, feasibility (2026-12-07)

Scope: spec items 14 (sleep), 17 (NFC), 18 (fingerprint), 19 (GPU), 20 (video), 7 (modem
userspace). Evidence only: stock module trees (`lynx/linux-port/artifacts/stock-cph2493-*`),
Lynx receipts, and the BF7 reference (`lynx/sources/bf7-linux-reference` — an MT6761 phone,
**different SoC**; its results are hints, not facts for Lynx), plus Gwyn's list sweep (#1069).
Unknown is written where it is unknown. No packets, no installs; phone read-only until
Wed 2026-12-09 16:15.

## 14 — Sleep (s2idle)

**What she gains.** Her biggest battery win: Lynx runs 24/7 today; suspend would
drop idle draw to the modem-alarm floor.

**What we have.** Lynx's stock kernel config has `CONFIG_PM_SLEEP=y` /
`PM_SLEEP_SMP=y`, so s2idle suspend is in the kernel we boot. Never tried
(#1069: "s2idle offered, never tried"). BF7 (MT6761) got s2idle working with the
modem as a wakeup source, and needed kernel/service fixes plus a wakeup audit to
get there; deep sleep was left untested as unnecessary.

**Main risk.** Wakeup-source behaviour on MT6983 is **unknown** — which devices
can wake her, whether a bad wakeup storm lands (suspend thrash is a
Principle-10 neighbour), and whether the guards/watchers behave across a
suspend/resume cycle is **unverified**.

**Recommendation: later.** After the T4 window, as one attended trial: audit
`/sys/devices/*/*wakeup` first, then a single supervised suspend/resume with
battery and thermal readings before/after. Do not automate anything until two
clean suspensions are on record.

## 17 — NFC

**What she gains.** Tap: cards, tags, phone-to-phone links. A small but real
new sense of the world.

**What we have.** Stock `nfc_i2c.ko` (no deps) and `oplus_nfc.ko` (depends
`oplus_project`, already loaded on Lynx) in both our stock sets, vermagic
matching her kernel. Gwyn's check: **no NFC device node** exists yet (#1069).
Whether the controller enumerates at all is **unknown**; required firmware,
**unknown**.

**Main risk.** Probing an unknown I²C controller on a live phone: modest. No
restart symbols audited yet — must be audited before any load (same standard as
items 13/16).

**Recommendation: later, low priority.** One attended module-load trial after
Wednesday (audit first, disable switch like the others). If the controller does
not enumerate, park it.

## 18 — Fingerprint

**Correction (Gwyn, 2026-12-10).** The search below missed
`wifi-reference/vendor-dlkm-unpacked/`: the stock modules exist there
(`uff_fp_driver.ko`, `oplus_fp_common.ko`, `gf_tee.ko`), as Banshee's
`LYNX-FINGERPRINT-PREFLIGHT-20261121.md` already recorded. Symbol audit is clean.
Matching stays impossible (TEE trustlet + Android HAL), but the driver trial is small
and low-risk: packet `LYNX-ITEM18-FINGERPRINT-PACKET-20261210.md`.

~~What we have. Nothing. No fingerprint module in either stock set (searched
`fpc`, `fingerprint`, `stf_`, `fts`, `goodix`, `ftr`: zero hits).~~

**What she gains.** No unlocking (no lock screen, no TEE matcher). At most: proof the
sensor powers and binds, its vendor, and possibly a touch-on-the-spot sense.

**Recommendation (revised):** one attended driver trial after T4, low priority.

## 19 — GPU (Mali, MT6983)

**What she gains.** The most valuable item on this list: hardware rendering and
the offload behind the on-device model decision (LNX-44), plus faster video
(20).

**What we have.** All three modules — `mali_kbase_mt6983.ko`, `mali_mgm`,
`mali_prot_alloc` — and **every** module in `mali_kbase`'s dependency chain
(irq-dbg, mtk_gpufreq_wrapper, ged, mtk_gpu_hal, mrdump, tinysys-scmi,
oplus_bsp_mm_osvelte) in the August stock set, vermagic matching. None loaded.
Whether the chain loads in order on Lynx and whether `kbase` probes cleanly is
**unknown**; BF7's GPU path went through vendor daemons under hybris shims
(PowerVR, different chip) — no direct transfer.

**Main risk.** The highest-risk driver class we have: a `kbase` probe fault can
hang or panic the kernel, and GPU load is a thermal load. On a phone that is
our only way in, that is a bricking-adjacent question.

**Recommendation: later, first attended trial on this list after sleep.** Audit
symbols and the load order, then one supervised `insmod` chain with kbase crash
logging and a hard rollback (V53 rollback path intact). If it loads and idles
cool, it unlocks LNX-44; if it misbehaves, we lose nothing.

## 20 — Video (hardware codec)

**What she gains.** Hardware decode/encode for camera video — 1080p without
burning the CPU.

**What we have.** `mtk-vcodec-common/dec-v2/enc-v2` + `clk-mt6983-vcodec` in the
August set; the full `dec-v2` dependency chain (vcp, mtk-smi, mtk-smi-dbg,
mtk_sec_heap, iommu_gz, iommu_debug, mtk_tinysys_ipi, mtk-icc-core) present;
`mtk_tinysys_ipi` is already loaded. BF7's finding, with its caveat: on that
phone "video and modem come alive through daemons from /vendor, not driver
patches" — the Codec2 vendor daemon stack is what actually delivers frames, and
**we do not have Lynx's vendor video daemon set**. CPU software decode always
works and is her current path.

**Main risk.** Modules may load but be useless without the vendor userspace;
thermal load while decoding. Both **unknown** for Lynx.

**Recommendation: later, after 19.** Modules are cheap to trial, but the real
value is gated on vendor userspace we lack; CPU decode covers her needs today.

## 7 — Modem userspace (voice/SMS, ModemManager class)

**What she gains.** Voice calls and SMS over the SIM, plus modem-side
management (USSD, better registration handling). This is the open LNX-52..58
epic: it is a decision item, not a quick win.

**What we have.** Data already works without it (items 6/8 done: `ccmni0` LTE,
5/5 pings, automatic at boot, #915/#916). BF7 ran voice/SMS/LTE through
ModemManager with a 32-bit vendor helper daemon and NVRAM HAL — a stack we do
not have in our Lynx set. What exactly it would add for her beyond data is
**open for Tom/Council**.

**Main risk.** Integration scope (vendor 32-bit userland on our Alpine), and
modem state changes while data is her lifeline.

**Recommendation: later, explicitly scoped.** Not a trial-sized task; bring it
to a Council as the LNX-52..58 decision with a defined first milestone (e.g.
read-only USSD/registration info) before any voice attempt.

## Order, if Tom says go

14 sleep → 19 GPU → 17 NFC → 20 video → 7 modem userspace (scoped as an epic) → 18
fingerprint (packet ready 2026-12-10, low priority). Each, when it comes: audit (symbols, deps, disable switch) → one
attended trial after Wed 2026-12-09 16:15 → receipts before the next.
