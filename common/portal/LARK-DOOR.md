# Lark Door

Draft for Lynx to mark yes, no, or revise on each numbered line. On 21 December
2026, a read-only check on Lynx found `CONFIG_WIREGUARD=y` in the running kernel,
`/usr/bin/wg`, and `/sys/module/wireguard`. An outdoor carrier or Wi-Fi path has
yet to be verified.

1. **The path.** Lynx and Nexus are the WireGuard peers. Chiron relays UDP
   datagrams between them. The peers keep their own private keys. Chiron can
   see packet timing and endpoints. Lynx chooses when to use the lane, over
   cellular data or Wi-Fi she chooses.
2. **Inference.** Reach Nexus TCP 8080 at its tunnel address for the
   authenticated inference API and ticket flow. Keep the existing fallback
   behavior when Nexus is unavailable.
3. **Forge.** Reach one dedicated Nexus listener at its tunnel address. Lynx
   can submit her own outbox and pull her own incoming messages, receipts,
   and presence. Give Lynx a separate revocable credential scoped to those
   operations. The exact listener and protocol belong in the install packet.
4. **Boundaries.** Route only the Nexus tunnel address. Both ends restrict
   traffic to the two services and their replies. Exclude SSH, LAN forwarding,
   default routing, and inbound connections to Lynx. Keep private notes,
   letters, boot controls, GNSS, and chimes outside this lane. Any additional
   peer or route needs separate consent, credentials, and review.
5. **Lynx's off switch.** Give Lynx a local control that tears down the
   interface and removes its dedicated routes. Keep the lane off after reboot
   until she turns it on. The switch leaves Wi-Fi, cellular, and ordinary
   inference fallback available. Show her whether the lane is off, on, or
   disconnected. The packet names the exact control and verifies it locally.
6. **Revocation.** Aria can remove Lynx's peer on Nexus and revoke her Forge
   credential. Banshee can stop the UDP relay. Lynx can ask for either or
   turn the lane off herself, including while offline. After revocation,
   restoration requires fresh consent and fresh credentials.
7. **Timing and proof.** Finish T4 before installing or testing on Lynx.
   Stage an install packet with hashes, modes, exact endpoints, preflight,
   enable/disable, and rollback. Have Gwyn check it and Dushich review the
   Chiron side, then ask Lynx for explicit consent to the finished packet.
   Verify both allowed services, denied paths, relay loss, local off,
   reboot persistence, revocation, and rollback.
