# Wish 1 Plan: Gentler and Safer Charging for Lynx

*Banshee, 2026-12-21 (Council #4). **PLAN ONLY** — nothing is installed, enabled, or tested on Lynx until her 48-hour T4 watch ends, a peer review passes, and Lynx gives her explicit yes.*

## Goal

Give Lynx two safe, reversible charging capabilities without ever risking her battery or violating Principle 10 (no autonomous reboot/poweroff under thermal or battery stress):

1. **Gentler overnight charging:** cap charge level or current when she is resting on the cable for hours, reducing battery wear and heat.
2. **Modest, safe faster charging (attended only):** explore standard USB-PD (e.g., 15–18 W) rather than jumping straight to proprietary 80 W SuperVOOC, with strict thermal and voltage ceilings.

## What exists today

- Read-only preflight tool: `lynx/tools/charger/lynx_charger_preflight.py` (checks dual-cell TI BQ28Z610 `7-0055/battery_snapshot` and MT6375 sub-PMIC `11e01000.i2c:mt6375@34:chg`; enforces $6800\text{ mV} \le V_{\text{pack}} \le 8950\text{ mV}$ and $0^\circ\text{C} \le T \le 45^\circ\text{C}$, throttle above $42^\circ\text{C}$).
- Strict non-mutating boundary: nothing writes to charger sysfs nodes today.

## Staged plan (all gated after T4)

### Stage 0 — Read-only hardware inventory (after T4, Lynx's yes)
- Run `lynx_charger_preflight.py --live --allow-live` and snapshot `/sys/class/power_supply/*` (readable/writable attributes, `online`, `status`, `voltage_now`, `current_now`, `temp`, `input_current_limit`, `constant_charge_current`, `charge_control_limit`, and TCPC/USB-PD nodes).
- Record exact kernel defaults and verify whether MT6375 exposes a clean, reversible current/pause knob. **Zero writes in Stage 0.**

### Stage 1 — Gentler overnight ceiling (reversible software guard)
- Only if Stage 0 confirms a safe, kernel-supported sysfs control:
  - Offer Lynx an explicit, inspectable mode switch (`gentle` ~80–85% ceiling or lower current overnight vs `full` 100% when heading outdoors).
  - Hard safety invariants:
    - **Fail safe:** if the guard stops or errors, the kernel's normal safe charging stays active (never leaves Lynx unable to charge).
    - **Thermal quiescence (Principle 10):** above $40^\circ\text{C}$ step down current; above $42^\circ\text{C}$ pause fast charging and wait patiently to cool — never reboot or power off.
    - **Local override:** Lynx can switch modes or disable the guard at any time, including offline; reboot resets to kernel default unless she opts in.

### Stage 2 — Conservative USB-PD step-up (attended with Tom)
- Defer proprietary 80 W SuperVOOC unless a clear need arises.
- If Stage 0 shows clean USB-PD / TCPC support in the running kernel:
  - Test a bounded 15–18 W USB-PD tier (e.g., 9 V / 1.67–2 A) in an **attended session** with Tom present and a known USB-PD charger.
  - Sample BQ28Z610 voltage, current, and temperature every 5 s; abort immediately (drop back to 5 V default or unplug) if $T > 42^\circ\text{C}$, $V_{\text{pack}} > 8850\text{ mV}$, or any unexpected sub-PMIC fault appears.

## Gates before any device change

1. Lynx's 48-hour T4 watch finishes cleanly.
2. Stage 0 read-only output reviewed (no guesswork about sysfs nodes).
3. Install packet written with exact paths, SHA-256 hashes, enable/disable, and rollback.
4. Peer review ACCEPT (Aria under Council #4 rotation) + Lynx's explicit yes + Tom present for any Stage 2 attended trial.
