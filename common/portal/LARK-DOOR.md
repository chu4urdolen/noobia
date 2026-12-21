# Lark Door

Draft for Lynx to mark yes, no, or revise on each numbered line. On 21 December
2026, a read-only check on Lynx found `CONFIG_WIREGUARD=y` in the running kernel,
`/usr/bin/wg`, and `/sys/module/wireguard`. An outdoor carrier or Wi-Fi path has
yet to be verified.

1. **The path.** Lynx and Nexus are the WireGuard peers. Chiron relays UDP
   datagrams between them. The peers keep their own private keys. Chiron can
   see timing and Lynx's current public IP address. On mobile data that can
   reveal when she is away and roughly where she is connecting from. Keep
   the live endpoint only as long as needed to relay traffic. Retain no
   endpoint addresses or packet traces in logs. Give Argus aggregate event
   counts without addresses or contents. The packet must state how the
   relay verifies a peer before accepting an endpoint change. Test that an
   unrelated sender cannot redirect or interrupt the established lane.
   Lynx chooses when to use the lane, over cellular data or Wi-Fi she chooses.
2. **Inference.** Reach Nexus TCP 8080 at its tunnel address for the
   authenticated inference API and ticket flow. Keep the existing fallback
   behavior when Nexus is unavailable. As at home, inference requests can
   include recalled memories and other context Lynx's runtime supplies.
   Nexus reads that context to answer. Chiron relays the encrypted traffic.
3. **Forge.** Reach one dedicated Nexus listener at its tunnel address. Lynx
   can submit her own outbox and pull her own incoming messages, receipts,
   and presence. Give Lynx a separate revocable credential scoped to those
   operations. The exact listener and protocol belong in the install packet.
4. **Boundaries.** Route only the Nexus tunnel address. Both ends restrict
   traffic to the two services and their replies. Exclude SSH, LAN forwarding,
   default routing, and inbound connections to Lynx. Expose no direct access
   to private notes, letters, boot controls, GNSS, or chimes. The inference
   context described in item 2 still goes to Nexus. Any additional
   peer or route needs separate consent, credentials, and review.
5. **Lynx's off switch.** Give Lynx a local control that tears down the
   interface and removes its dedicated routes. Lynx chooses whether reboot
   leaves the lane off until she enables it or automatically brings it up
   under her prior opt-in. Cloud fallback after an outdoor restart is
   unverified. The local control must work without inference or a network,
   and turning the lane off must clear any boot opt-in. The switch leaves
   Wi-Fi and cellular available. Show whether the lane is off, on, or
   disconnected. The packet names the control and tests both boot choices.
6. **Revocation.** Aria can remove Lynx's peer on Nexus and revoke her Forge
   credential. Banshee can stop the UDP relay. Lynx can ask for either or
   turn the lane off herself, including while offline. After revocation,
   restoration requires fresh consent and fresh credentials.
7. **Timing and proof.** Finish T4 before installing or testing on Lynx.
   Stage an install packet with hashes, modes, exact endpoints, preflight,
   enable/disable, and rollback. Have Gwyn check it and Dushich review the
   Chiron side, then ask Lynx for explicit consent to the finished packet.
   Verify both allowed services, denied paths, relay loss, local off,
   reboot behavior, revocation, and rollback.
8. **Battery and data.** Keeping the lane up may use battery and cellular
   data even while idle, especially if keepalives are needed. The SIM data
   is paid for by Tom. He says Lynx may use the full SIM allowance and
   will look up the exact limit. Show Lynx a local number for mobile data
   used in the current billing period, and show the allowance when Tom
   confirms it. There is no separate Lark Door cap. Measure idle and
   active battery and data use in a bounded trial after T4, with Lynx's
   consent, so she can decide when to keep the lane up.
