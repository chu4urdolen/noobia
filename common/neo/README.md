# NanoPi NEO / Iris adapter work

The original NanoPi NEO boots Armbian community Debian 13 (kernel 6.18.54).
Its direct Ethernet link to Nexus uses NetworkManager's shared connection:
Nexus `10.42.77.1/24`; Neo receives `10.42.77.28` by DHCP. The link was
unavailable earlier on 2026-12-12 and returned after Neo restarted. Its pinned
SSH host key, NanoPi NEO model, hostname `nanopineo`, Ethernet MAC
`02:81:76:b7:66:6f`, and Iris USB NCM address were verified that evening.
Recheck the live identity before any Iris autonomy install.
Nexus can log in as `noob` with `/home/aria/.ssh/noobia_neo`. First-boot
recovery passwords are in the ignored, mode-0600 `neo/private/` directory.

Current hardware status (2026-10-01): Neo sees Iris's native USB port as
`303a:4000` and Linux binds `cdc_ncm`. The USB interface is
`enx32eda00c7e99`, with DHCP address `192.168.77.2/24` and gateway
`192.168.77.1`. Iris runs combined firmware `0.7.3-usb-control`.

The audio HAT is FriendlyElec's NanoHat PCM5102A. Its I2S0 device-tree overlay
is [nanohat-pcm5102a.dts](nanohat-pcm5102a.dts), installed on the Neo as
`/boot/overlay-user/nanohat-pcm5102a.dtbo` and selected by `user_overlays`
in `/boot/armbianEnv.txt`. The original boot settings are backed up as
`/boot/armbianEnv.txt.before-nanohat-20260928`. ALSA enumerates the card and a
48 kHz, 16-bit stereo `speaker-test` completed successfully; audible output
has not yet been confirmed by a human with speakers attached.

The separate Espressif USB-dongle experiment is archived under
`iris/adapter_wifi/`; it replaced the Noob runtime and was rolled back.
`iris/firmware/iris_combined/` is the integration project: Iris keeps her
Noob/VM and BLE command path while native USB offers Neo a routed network
interface. End-to-end checks passed: Neo pinged Iris over USB, pinged
`1.1.1.1` bound to the USB interface, resolved a hostname, and received HTTP
200 over HTTPS with curl bound to USB. With Ethernet disconnected, the USB
route carried the default route and `apt-get update` downloaded package
indexes successfully. DNS did not initially work in that Ethernet-free state;
setting `8.8.8.8` on the USB interface with `resolvectl` fixed it. That
override is runtime-only and may need to be reapplied after reboot. Iris still
answered BLE `PING`, `WIFI_STATUS`, and `VM_STATUS` during the network checks.
The USB adapter re-enumerated and renewed DHCP after reboot. Neo's dedicated
Ethernet link to Nexus remains available as a fallback; while both links are
up, their equal route metrics can make the chosen default route vary.

Neo can command Iris over that private USB link. The currently installed
user-owned `/home/noob/irisctl-usb` client speaks Noob `NRP/1` directly to
`192.168.77.1:4242`. Staged source in `common/neo/irisctl-usb` instead uses
the local NRP broker; see `../../iris/senses/BROKER_PACKET.md` for the reviewed
cutover. Examples after that packet:

    /home/noob/irisctl-usb ping
    /home/noob/irisctl-usb info
    /home/noob/irisctl-usb caps
    /home/noob/irisctl-usb call WIFI_STATUS
    /home/noob/irisctl-usb status
    /home/noob/irisctl-usb load program.nvm
    /home/noob/irisctl-usb run

`load`, `run`, and other mutating commands should only be used when the
current saved VM may be replaced. After flashing `0.7.3`, USB `PING`, `INFO`,
`CAPS`, `TIME_NOW`, `WIFI_STATUS`, and VM `STATUS` were verified. The listener
is bound to Iris's USB address; a connection to her Wi-Fi address on port 4242
was refused. This is an unauthenticated local control protocol, so do not
expose the USB subnet through another router or port forward.

Iris can also proxy a small whitelist of Neo-owned Linux functions back over
the same private USB network. `tools/noob-neod.c` is the companion NRP/1
endpoint; it binds to `192.168.77.2:4243` when configured with
`tools/noob-neod.conf.example`. It exposes capability discovery and bounded IR
scan start/status/read/stop operations—never arbitrary shell execution. The
FriendlyELEC PCM5102A NanoHat contains a VS1838B receiver, but the current Neo
kernel has not registered an `/sys/class/rc/rc0` device, so IR scanning reports
unavailable until Linux IR driver/device-tree support is enabled.

This Armbian image provides `analog-codec`, not a generic I2S DAC overlay;
the former is for the H3's on-chip analog codec, not this external HAT.

## Camera images for the OLED

[`tools/iris-photo-gif`](tools/iris-photo-gif) accepts any Pillow-readable
image or captures/downloads a JPEG from Iris over the USB control link. It
auto-stretches contrast, dithers to pure black and white, and writes a square
128×128 GIF by default for the SH1107 OLED. See
[`tools/README.md`](tools/README.md) for setup and options.
Use [`tools/iris-gif-oled`](tools/iris-gif-oled) to render that GIF on the
screen (`sudo` may be needed for `/dev/i2c-0`).

## Ethernet-free SSH

Neo's SSH server listens on all interfaces, but Iris's USB-to-Wi-Fi NAT does
not forward inbound TCP. Neo therefore opens an outbound SSH tunnel to Nexus,
bound to its USB address `192.168.77.2`. The tunnel exposes Neo's SSH only on
Nexus loopback port 2222; it is not open on the LAN. On Nexus, use:

    /noobia/common/neo/ssh-neo

The private tunnel key stays on Neo at `/home/noob/.ssh/noobia_tunnel`. Nexus
authorizes it only for port forwarding to loopback port 2222. The reconnect
loop is `/home/noob/neo-reverse-ssh.sh`, configured by
`/home/noob/neo-tunnel.conf`; a user cron `@reboot` entry launches it before
login. Its source files are kept here as [neo-reverse-ssh.sh](neo-reverse-ssh.sh),
[neo-tunnel.conf](neo-tunnel.conf), and [noob-crontab](noob-crontab). The loop
retries every 15 seconds after disconnection and prevents duplicate instances
with `flock`. Nexus's Noobia Wi-Fi profile statically uses `192.168.100.106` (profile MTEL-4064; the old `.6` profile no longer autoconnects);
if that changes, update `NEXUS_WIFI_ADDRESS` in Neo's config.
`journalctl -t neo-reverse-ssh` on Neo shows reconnect events.
