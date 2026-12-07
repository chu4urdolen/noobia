# Lynx Install Packet — Item 10: Wired USB Rescue Path (`mtu3` + CDC NCM Gadget)

- **Author:** Banshee, 2026-12-07
- **Status:** **READY FOR REVIEW — DO NOT INSTALL BEFORE T4 48-HOUR WINDOW ENDS (Wed 2026-12-09 ~16:15 EET).**
- **Scope:** Offline audit + install packet for a wired USB CDC NCM rescue SSH path (`10.77.0.2/30:2222` on Lynx ↔ `10.77.0.1/30` on Nexus) so Nexus can still reach Lynx over USB if Wi-Fi AP drops. **Plain scope limit:** this OpenRC service runs in Alpine userspace, so it helps **only when Alpine is up** — it does **not** run in BusyBox rescue.
- **No phone modifications performed.** All live facts below come from strictly read-only queries on boot `c91fa923` (V55w).

---

## 1. Offline Module & Kernel Audit

Live kernel: `5.10.149-android12-9-o-g311738fbb5a8 #1 SMP PREEMPT Thu Aug 10 05:59:25 UTC 2023 aarch64`

### 1.1 Built-in kernel capabilities (already `=y` in `/proc/config.gz`)
Zero extra gadget `.ko` modules are needed:
- `CONFIG_USB_LIBCOMPOSITE=y`
- `CONFIG_USB_CONFIGFS=y`
- `CONFIG_USB_CONFIGFS_NCM=y` (`CONFIG_USB_F_NCM=y`) — standard CDC NCM Ethernet (supported natively on Linux `cdc_ncm`, macOS, and Windows 11)
- `CONFIG_USB_CONFIGFS_ECM=y`, `CONFIG_USB_CONFIGFS_RNDIS=y`, `CONFIG_USB_CONFIGFS_ACM=y` (also built in; NCM chosen as cleanest standard Linux host driver)
- `CONFIG_USB_MTU3_DUAL_ROLE=y`

*(Stock `vendor-dlkm` also contains `mtk_u_ether.ko` / `mtk_usb_f_rndis.ko`, which depend on `rps_perf`; they are unnecessary because standard `ncm.usb0` is built in.)*

### 1.2 Modules already loaded on Lynx (read-only `/proc/modules`, boot `c91fa923`)
- `phy_mtk_xsphy` — **already loaded and bound** to `/sys/devices/platform/soc/11e43000.usb-phy0` (`driver -> mtk-xsphy`). This resolves Dushich's Nov 21 open question (`LYNX-USB-MTU3-BOOT-ANALYSIS-20261121.md` §5): the USB PHY is already driven.
- `mt6375`, `mt6375_charger`, `charger_class`, `pd_dbg_info`, `tcpc_class`, `tcpc_mt6375`, `mtk_chg_type_det`, `tcpci_late_sync` — charging & Type-C stack already loaded.
- `/sys/kernel/config/usb_gadget` — configfs already mounted.

### 1.3 Modules to stage (from `stock-cph2493-August-eu-ota/vendor-ramdisk-unpacked/lib/modules/`)

| File | Mode | SHA-256 | `depends` | `vermagic` |
| --- | --- | --- | --- | --- |
| `/lib/modules/5.10.149-android12-9-o-g311738fbb5a8/xhci-mtk-hcd.ko` | `0644` | `5a871883c90b63b9fb2b218f0e1b87baf1e65abada8472ee38062316292febbb` | *(none)* | `5.10.149-android12-9-o-g311738fbb5a8 SMP preempt mod_unload modversions aarch64` |
| `/lib/modules/5.10.149-android12-9-o-g311738fbb5a8/mtu3.ko` | `0644` | `d3c59fa794a6e02f014dd0de660592bb66c9d7f8eb941c1d1183f8a3322bb467` | *(none)* | `5.10.149-android12-9-o-g311738fbb5a8 SMP preempt mod_unload modversions aarch64` |

### 1.4 Scripts to install

| Source (repo) | Target (Lynx) | Mode | SHA-256 |
| --- | --- | --- | --- |
| `lynx/tools/usb_rescue/lynx-usb-rescue.sh` | `/usr/libexec/lynx/lynx-usb-rescue.sh` | `0755` | `72e17120d857938919f949f5e4b432d810b65cf3beb76e146d18a19b504a98b0` |
| `lynx/tools/usb_rescue/lynx-usb-rescue.initd` | `/etc/init.d/lynx-usb-rescue` | `0755` | `ac2fda0881dc8419fc393d1ce49df0bf065db5ac7ef5127684219a0030ee477d` |

### 1.5 Why `xhci-mtk-hcd.ko` is loaded first (and gated)
Per `LYNX-USB-MTU3-BOOT-ANALYSIS-20261121.md`, stock `mtu3.ko` host-init stores the xHCI child's driver pointer without a NULL check (`0x54d4..0x54e0`). `lynx-usb-rescue.sh` therefore:
1. Loads `xhci-mtk-hcd.ko` first (bounded `timeout -k 2 10 insmod`).
2. Gates on `grep -q '^xhci_mtk_hcd ' /proc/modules` (up to 5 s). If absent, **withholds `mtu3.ko`** and logs `status=withheld`.
3. Only then loads `mtu3.ko`.

### 1.6 Why `extcon-mtk-usb.ko` is NOT loaded
- DT node `/sys/firmware/devicetree/base/soc/usb0@11201000` has `mediatek,force-vbus` and `usb-role-switch`, and **no `extcon` property**. `mtu3.ko` does not need `extcon-mtk-usb.ko` to probe.
- `extcon-mtk-usb.ko` (`11345126...`) calls `tcpc_dev_get_by_name`, `regulator_set_current_limit`, and `usb_role_switch_set_role` on `mt6375@34:chg`. Omitting it avoids any interference with `mt6375_charger` or accidental OTG host-mode VBUS sourcing.

### 1.7 Why a dedicated Dropbear listener is needed
Live `ss -tlnp` on boot `c91fa923` shows Dropbear is bound specifically to `192.168.100.107:2222` (not `0.0.0.0:2222`). `lynx-usb-rescue.sh` therefore starts a second key-only Dropbear (`-s -j -k`) bound **only** to `10.77.0.2:2222` using the existing host key, leaving the Wi-Fi Dropbear untouched. `usb0` gets `10.77.0.2/30` with **no default route**, so it can never hijack Wi-Fi (`192.168.100.0/24`) or Vivacom LTE (`ccmni0`).

---

## 2. Charging & Power-on-by-USB Risk Analysis

1. **Power-on-by-USB behaviour (observed 2026-12-07 16:05):** Hardware PMIC/bootloader behaviour when VBUS is present while powered off. Loading `mtu3.ko` in Alpine userspace has **zero effect** on off-state USB power-on.
2. **OTG VBUS sourcing risk (honest status + attended check):** `usb0@11201000` has `dr_mode = "otg"` + `mediatek,force-vbus` (no `extcon`). Offline binary audit of `mtu3.ko` confirms it registers both a sysfs `mode` attribute (`sysfs_create_group` / `mode_store`, accepting `device`/`host`) and `usb_role_switch` (`ssusb_role_sw_set`). Omitting `extcon-mtk-usb.ko` avoids automatic TCPC host-role switching, and `lynx-usb-rescue.sh` writes `device` to `/sys/devices/platform/soc/11201000.usb0/mode` if writable. **However, `mtu3`'s exact default role at probe before that write is not yet proven on live hardware** — Phase 1 attended trial MUST inspect `cat /sys/devices/platform/soc/11201000.usb0/mode` and confirm `mt6375_charger` does not source 5 V VBUS.
3. **Charging current while connected to Nexus vs wall charger:**
   - Connected to Nexus (USB host): `MaxPower=500` negotiates standard 500 mA SDP charging (same as any USB peripheral).
   - Connected to wall charger (DCP, no USB host): D+/D- remain shorted by the charger, no USB enumeration occurs, and `mt6375_charger` negotiates normal wall charging.
   - **Attended Phase 1 verification must explicitly confirm** `mt6375_charger` / `battery_snapshot` shows `gauge_current_ma_signed > 0` and normal charging both on Nexus USB and on the wall charger after `mtu3` loads.

---

## 3. Preflight (read-only, run on Lynx before install)

```sh
uname -r                                                  # expect: 5.10.149-android12-9-o-g311738fbb5a8
ls -ld /sys/devices/platform/soc/11e43000.usb-phy0/driver # expect: symlink -> mtk-xsphy
ls -ld /sys/devices/platform/soc/11201000.usb0            # expect: exists
ls -ld /sys/kernel/config/usb_gadget                      # expect: exists
ls /sys/class/udc                                         # expect: dummy_udc.0 only before load
```

---

## 4. Install Commands (TWO PHASES — attended only, AFTER T4 window closes Wed 2026-12-09 16:15)

### Phase 1: Stage & attended manual trial (no boot auto-start yet)
```sh
KVER=5.10.149-android12-9-o-g311738fbb5a8
mkdir -p /lib/modules/$KVER /usr/libexec/lynx
# Copy xhci-mtk-hcd.ko, mtu3.ko -> /lib/modules/$KVER/ (0644)
# Copy lynx-usb-rescue.sh -> /usr/libexec/lynx/lynx-usb-rescue.sh (0755)
# Copy lynx-usb-rescue.initd -> /etc/init.d/lynx-usb-rescue (0755)
sha256sum /lib/modules/$KVER/xhci-mtk-hcd.ko /lib/modules/$KVER/mtu3.ko \
          /usr/libexec/lynx/lynx-usb-rescue.sh /etc/init.d/lynx-usb-rescue
# Verify all 4 hashes match Section 1.3 & 1.4, then run attended:
/usr/libexec/lynx/lynx-usb-rescue.sh --start
```

### Phase 2: Enable at boot (ONLY after Phase 1 passes both USB SSH and charging checks)
```sh
rc-update add lynx-usb-rescue default
```

---

## 5. Verification (Expected Output)

1. **On Lynx:**
   - `/usr/libexec/lynx/lynx-usb-rescue.sh --status` prints:
     `disabled=no xhci=present mtu3=loaded udc=11201000.usb0 bound=11201000.usb0`
   - `cat /run/lynx/usb-rescue.state` contains `status=ready` and `ip=10.77.0.2/30`.
   - `ip route` shows NO default route via `usb0` (Wi-Fi `192.168.100.1` and LTE `ccmni0` untouched).
   - `ss -tlnp | grep 10.77.0.2:2222` shows dedicated Dropbear listening.
   - Battery check (`cat /sys/bus/i2c/devices/7-0055/battery_snapshot`): `temperature_error=0`, positive charging current on wall charger.
2. **On Nexus (with USB cable connected):**
   - `lsusb` shows `1d6b:0104 Linux Foundation Multifunction Composite Gadget` (`Lynx USB Rescue`).
   - Host `cdc_ncm` creates interface (e.g. `enx026e6f6f6201`); configuring `sudo ip addr add 10.77.0.1/30 dev <iface> && sudo ip link set <iface> up` allows `ping -c 3 10.77.0.2` and SSH to `10.77.0.2:2222`.

---

## 6. Disable Switch & Rollback

- **Disable switch (instant, survives reboot):**
  ```sh
  touch /etc/lynx/usb-rescue.disable
  /usr/libexec/lynx/lynx-usb-rescue.sh --stop
  ```
- **Full rollback:**
  ```sh
  rc-update del lynx-usb-rescue default 2>/dev/null || true
  /usr/libexec/lynx/lynx-usb-rescue.sh --stop
  rm -f /etc/init.d/lynx-usb-rescue /usr/libexec/lynx/lynx-usb-rescue.sh \
        /lib/modules/5.10.149-android12-9-o-g311738fbb5a8/mtu3.ko \
        /lib/modules/5.10.149-android12-9-o-g311738fbb5a8/xhci-mtk-hcd.ko
  ```
  *(Note: intentionally does NOT `rmmod mtu3` on a live kernel; unbinding `UDC` and stopping Dropbear cleanly disables the USB gadget immediately, and the next normal reboot leaves both modules unloaded.)*

---

## 7. Attendance & Offline Tests

- **Attendance:** Phase 1 requires **attended** execution with Tom + Nexus USB cable present (and after the 48-hour T4 window closes on Wed 2026-12-09 ~16:15 EET).
- **Offline tests:** `python3 /noobia/lynx/tools/usb_rescue/test_usb_rescue.py -v` — **5/5 OK** (`sh -n`, Principle-10 forbidden-word scan, disable-switch no-op, xhci-absent gate withholds `mtu3`, happy path load order + NCM bind + no default route + clean `--stop`, failed `ip` still records honest state line, `after lynx-dropbear`).
