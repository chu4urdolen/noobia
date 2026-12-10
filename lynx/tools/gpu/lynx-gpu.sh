#!/bin/sh
# Lynx Mali-G710 bring-up trial (spec item 19), one tier per call, attended only.
# Loads the stock MT6983 GPU module chain in dependency order, tier by tier, so a
# person can check health between tiers and stop at the first problem.
# Never at boot. Never rmmod, reboot or poweroff. Never touches gpueb's
# force_trigger_wdt proc file.
set -eu

MOD_DIR="${LYNX_GPU_MOD_DIR:-/lib/modules/$(uname -r)}"
FW_FILE="${LYNX_GPU_FW_FILE:-/lib/firmware/mali_csffw.bin}"
PROC_MODULES="${LYNX_GPU_PROC_MODULES:-/proc/modules}"
DISABLE_FILE="${LYNX_GPU_DISABLE_FILE:-/etc/lynx/gpu.disable}"
STATE_FILE="${LYNX_GPU_STATE_FILE:-/run/lynx/gpu.state}"
DEV_NODE="${LYNX_GPU_DEV_NODE:-/dev/mali0}"
INSMOD_BIN="${LYNX_GPU_INSMOD:-/sbin/insmod}"

# Already resident on V55w (checked 2026-12-10): irq_dbg mrdump tinysys_scmi
# oplus_bsp_mm_osvelte mtk_tinysys_ipi mtk_battery_oc_throttling
# mtk_low_battery_throttling mtk_pbm mediatek_drm system_heap mtk_mbox emi_mpu.
PREREQS="irq_dbg mrdump tinysys_scmi oplus_bsp_mm_osvelte mtk_tinysys_ipi mtk_battery_oc_throttling mtk_low_battery_throttling mtk_pbm mediatek_drm system_heap mtk_mbox emi_mpu"
TIER1="mtk_gpu_hal mtk_bp_thl"                  # helpers, no GPU hardware
TIER2="mtk-ssc sspm_v3 mtk_qos gpueb"            # power/firmware controllers (mtk-ssc sets a regulator); mtk_qos needs sspm_v3
TIER3="mtk_gpufreq_wrapper mtk_gpufreq_mt6983 mtk_gpu_qos ged"   # GPU frequency (wrapper + platform driver), QoS, GED
TIER4="mali_prot_alloc_mt6983 mali_mgm_mt6983 mali_kbase_mt6983"   # the GPU itself (CSF firmware)

log() { printf 'lynx-gpu: %s\n' "$*"; }
write_state() {
    mkdir -p "$(dirname "$STATE_FILE")" 2>/dev/null || true
    printf '%s\n' "$*" > "$STATE_FILE" 2>/dev/null || true
}
kname() { printf '%s' "$1" | tr '-' '_'; }
mod_loaded() { [ -r "$PROC_MODULES" ] && grep -q "^$(kname "$1") " "$PROC_MODULES"; }
tier_mods() {
    case "$1" in
        1) echo "$TIER1" ;; 2) echo "$TIER2" ;; 3) echo "$TIER3" ;; 4) echo "$TIER4" ;;
        *) return 1 ;;
    esac
}
tier_done() {
    for m in $(tier_mods "$1"); do mod_loaded "$m" || return 1; done
    return 0
}

cmd_status() {
    dis=no; [ -e "$DISABLE_FILE" ] && dis=yes
    out="disabled=$dis"
    for t in 1 2 3 4; do
        n=0; total=0
        for m in $(tier_mods "$t"); do
            total=$((total + 1)); mod_loaded "$m" && n=$((n + 1))
        done
        out="$out tier$t=$n/$total"
    done
    fw=absent; [ -f "$FW_FILE" ] && fw=present
    dn=absent; [ -e "$DEV_NODE" ] && dn=present
    printf '%s firmware=%s dev=%s\n' "$out" "$fw" "$dn"
}

cmd_tier() {
    t="$1"
    mods="$(tier_mods "$t")" || { log "unknown tier $t (1..4)"; return 2; }
    if [ -e "$DISABLE_FILE" ]; then
        log "disabled via $DISABLE_FILE; skipping"; write_state "status=disabled"; return 0
    fi
    for req in $PREREQS; do
        if ! mod_loaded "$req"; then
            log "prerequisite $req not loaded; skipping"
            write_state "status=skipped reason=missing_${req}"; return 0
        fi
    done
    prev=1
    while [ "$prev" -lt "$t" ]; do
        if ! tier_done "$prev"; then
            log "tier $prev is not complete; run it (and check health) first"
            write_state "status=skipped reason=tier${prev}_incomplete"; return 0
        fi
        prev=$((prev + 1))
    done
    if [ "$t" = 4 ] && [ ! -f "$FW_FILE" ]; then
        log "CSF firmware missing: $FW_FILE"
        write_state "status=failed reason=missing_firmware"; return 1
    fi
    for m in $mods; do
        mod_loaded "$m" && continue
        f="$MOD_DIR/$m.ko"
        if [ ! -f "$f" ]; then
            log "module missing: $f"; write_state "status=failed tier=$t reason=missing_$(kname "$m")"; return 1
        fi
        log "insmod $m"
        if ! "$INSMOD_BIN" "$f"; then
            log "insmod failed: $m (stop here; read dmesg)"
            write_state "status=failed tier=$t reason=insmod_$(kname "$m")"; return 1
        fi
    done
    dn=absent; [ -e "$DEV_NODE" ] && dn=present
    log "tier $t loaded; dev=$dn. Check health before the next tier."
    write_state "status=tier${t}_loaded dev=$dn"
}

case "${1:---status}" in
    --status) cmd_status ;;
    --tier) cmd_tier "${2:-}" ;;
    *) printf 'Usage: %s [--status | --tier 1|2|3|4]\n' "$0" >&2; exit 2 ;;
esac
