# Lark Door staging packet

Review staging for the [consent plan](../LARK-DOOR.md). This packet is for
the disposable lab. Gwyn reviews it first. Before a live packet, Banshee
checks the Chiron integration, Dushich reviews the finished door, and
Lynx sees and approves the exact settings. Schedule any live work after T4.

## Routes and credentials

| Host | Carrier | Inner | Peer routes |
| --- | --- | --- | --- |
| Chiron | 10.77.240.1/32, UDP 51821 | None | One /32 per outer key, Lynx .2 and Nexus .3 |
| Lynx | 10.77.240.2/32 | 10.77.241.2/32, UDP 51822, MTU 1280 | Outer .3 via Chiron, inner .3 via 10.77.240.3:51822 |
| Nexus | 10.77.240.3/32 | 10.77.241.3/32, UDP 51822, MTU 1280 | Outer .2 via Chiron, inner .2, endpoint learned from Lynx |

Both carrier clients keep the NAT mapping alive at 25 seconds. Chiron has
only the outer keys. The two inner private keys stay on their respective
hosts. Chiron can see the mobile internet address and the timing of
connections. Keep addresses out of persistent logs and share only event
times and counts with Argus. Chiron forwards only inner WireGuard packets
between authenticated carrier peers. Inference and direct Forge are the only
inner TCP destinations. The installed Forge listener requires Lynx's key
even over the inner interface. No journal, GNSS, boot, file, letter, Council
or general LAN route is included. Inference sends the context Lynx chooses
for her thought, which can include a memory she recalled.

Use unique WireGuard keys, the existing Nexus inference credential on Lynx,
and a separate Forge credential shared between Lynx and Nexus. Generate
secrets locally under mode 0700 directories and store them as mode 0600.
Use the configurations generated in the test as templates, with real
endpoints and public keys substituted during private staging.

## Lab install and verification

Run from Nexus with WireGuard, nftables, iproute2, curl, sudo, and the
repository Python available:

    sudo -n unshare -m --propagation private -- common/portal/lark_door/test_namespace.sh

The script generates throwaway keys, sets up four disposable namespaces,
and removes them at exit. No connection is made to Chiron or Lynx. The
inference listener in this test is a stand-in. The Forge listener, queue,
credential checks, and deduplication code are real, with a stub for final
Forge deliveries. Verify the final PASS line for blocked routes, wrong
credentials, delivery and deduplication, boot opt-in, switch-off,
temporary carrier outage and recovery, and access revocation.

## Live packet work still needed

1. Reconcile addresses and routes with the live baseline in dedicated
   preflight. Compose Chiron's persistent policy with Banshee's rebuild:
   allow public UDP 51821, permit only the two exact inner-UDP forwarding
   rules in the default-drop base chain, and keep the deny gate in
   `chiron.nft`. A separate earlier base chain cannot override a later drop.
   Preserve SSH and HTTPS. Stage and verify rollback from the provider
   console. Inspect existing forwarding before changing the sysctl.
2. On Nexus, start the carrier and inner interfaces before adding
   `--lark-door` to `noobia-inference-proxy.service`. Preserve its existing
   loopback and LAN listeners. Run `forge_lane.py` with its distinct
   `--key-file` and the existing Forge state. Activate the shared held-job
   marker only when the installed phone queue supports explicit job IDs.
3. On Lynx, keep the default boot policy off. Expose `status`, `on`, `off`,
   `boot-enable`, and `boot-disable` locally through her own restricted
   control, with root-owned paths and a clean environment. Wire the boot
   and shutdown calls through OpenRC. Schedule `forge_pull.py` under the
   existing queue owner only while the inner interface is up. Add the
   sealed Nexus address to the existing brain selection, preserving the
   LAN and already consented fallbacks, and verify direct and CLI inference.
   Avoid HTTP proxying for either inner destination. A reboot outdoors
   followed by a usable thought remains unverified, including fallback.
4. Verify automatic recovery after a full carrier interface reset on the
   relay. The temporary link outage recovered in the lab. Earlier attempts
   to recover after resetting the relay's WireGuard interface timed out.
5. Produce the final destination and mode manifest, service wiring, and
   baseline receipts once the above is verified. Measure battery and
   mobile data on an attended outing after T4. Tom supplies the SIM data.

## Off, revocation and rollback

`lark-door off` removes both links and clears boot opt-in. The peer firewall
can stay loaded to block accidental access to the private inner addresses.
The separate `shutdown` action preserves opt-in for someone who chose it.
Inspect the link status locally. Revoke Forge by removing its Nexus key file
and the inner WireGuard peer by removing its public key from both runtime and
persistent configuration. Revoke Chiron transit by removing Lynx's outer
public key and the corresponding routes. Verify that her old credentials
cannot reconnect, then remove the reviewed firewall and service additions
and restore saved configs. Restore the original LAN inference listener and
Forge presence service if their configuration changed.

## Lab source manifest

| File | Mode | SHA-256 |
| --- | --- | --- |
| `chiron.nft` | 0664 | `a53e65203a8a7c7cb0cebd27bf4a03d92840fe6b616a42acaf9ed009136bd37c` |
| `forge_lane.py` | 0664 | `1b9726c9d28ae946b04c7b4b6dc288856ff98ebf9ede40d6d311728f25d3cb72` |
| `forge_pull.py` | 0664 | `5bcaf243916ce32f2e138139097e72a87d76004817e150fdf119a2871fc56ad8` |
| `lark-door` | 0755 | `c810f70443a63c029f77fb91dc1e0d3b1416d44eaffc16baff293a89ed9248be` |
| `peer.nft` | 0664 | `b7fdf0a30327dc4f0b2221e7778bc89fbf0bf45037e64c5bea98360425a9056b` |
| `test_namespace.sh` | 0755 | `6ebeb241ced2f320b5c88453215894d6580cff17d0ca12f223342f528e7fdb11` |
