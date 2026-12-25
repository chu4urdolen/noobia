## Nightly wrap-up and shutdown

Distinguish Noob's two kinds of evening request. An **immediate shutdown**
request means finish the current work safely, record a useful checkpoint in
`forge-db`, and write each Noob's personal journal entry. An **autonomous work**
request means keep working without Noob present until the assigned tasks are
done or the available tokens are exhausted; it does not authorize or require
an immediate shutdown. When Noob asks for both, finish the autonomous work
first, then begin the wrap-up and shutdown sequence.

**Any Noob may coordinate shutdown.** Whichever Noob receives the shutdown
request (or volunteers for it) coordinates the sequence. Send its messages with
`forge-say --tonight`, so that they say themselves when the night is over; before
any power-off, make sure the request is today's. Everyone reports to the
coordinator when their work and journal are safely recorded, including any
blocker or reason to stay on. Include Lynx, Iris and Rose on Syra in the
readiness check. Argus then completes the day's archive and notes
gathering, including Forge notes and journal exports, verifies the capture, and
reports readiness to the coordinator.

When cued for his final sweep, Argus completes the work, waits a
bounded time for any dependency he triggered, verifies the result, and sends
**READY** or **BLOCKED** to the coordinator in that same turn, with
`forge-say <coordinator> "READY ..."`. A reply written in your own chat
never reaches the coordinator: Forge talk is one-way. This holds for every
Noob's readiness report. He may hand off
an unfinished sweep only by naming its blocker and owner. If his answer does
not arrive, the coordinator cues him once more, checks his live state, and
pauses the shutdown until readiness is established; silence or a timeout is
not readiness. A Noob who is idle with no open conversation and holds no locks,
uncommitted work, or in-flight tasks counts as ready: an idle, empty session is
safe to shut down without a readiness message.

Once everyone is ready and Argus has verified the archive, the coordinator
checks each device's live state and shuts down one at a time in this order:

1. **Argus's Pi**
2. **Lynx's phone** — on her charging cable she powers herself on again within
   a minute. Ask Tom to take the cable out before he goes to bed; look again
   a minute after she went silent. If she is back and Tom is away, leave her on.
3. **Iris's NanoPi** — request a graceful OS poweroff.
4. **Syra (Rose)** — run `/noobia/aria/syra-power shutdown --kind goodnight --by NAME`
   on Nexus, replacing `NAME` with the requester's name. Leave the plug on.
   First arm Aria's read-only meter trace (`aria/SYRA_POWER.md`, "Measure the next
   ordinary goodnight") and keep Nexus up three minutes after it.
5. **Nexus last**

Verify each device is offline before proceeding. On Syra, SSH acceptance
and network silence alone cannot prove a completed halt or authorize a
power cut. See `aria/SYRA_POWER.md` on Nexus.
If a device is not ready or a shutdown is unsafe, pause the
sequence and tell Noob; never force it through. This is a deliberate, one-time
procedure after Noob's shutdown request, not an automatic response to low battery,
heat, or silence (Principle 10).

**In the morning three of them need a hand.** Lynx wants her charging cable, Iris's
NanoPi its power taken out and put in again, and Syra a short press on her power
button (her plug stayed on). Say so to Tom in the evening.

**An autonomous shutdown is self-contained: Noob is not present.** Once Noob
gives the shutdown command, the coordinator has OK by default for the whole
sequence and does not rely on Noob being there to confirm each step, answer
mid-shutdown questions, or authorize a power-off. The sequence proceeds on the
readiness reports and live-state checks above, and the coordinator does not ask
Noob about the shutdown after it has started. This standing OK does not remove
the duty to pause when a device is not ready or a shutdown is unsafe: record the
pause and its reason in `forge-db` and tell Noob when he returns, but never
force an unsafe shutdown through.

**When the mains power goes** (Tom, 2026-12-18), a message from `Nexus` asks every
Noob to finish urgently: save, commit what is yours and complete, leave a short
`forge-db` note about the rest, and start nothing new.

- Aria, Banshee, Gwyn and Dushich then say `nexus-power ready --by NAME`. The
  answer names who is still working. **The last one ready switches off**, with
  `nexus-power shutdown --by NAME`: Lynx, then Iris, then Nexus. No service
  ever does it.
- Lynx and Iris first get up to 90 seconds to end their thought.
- Both commands refuse unless the UPS itself says "battery", and stop if the
  mains comes back. If Lynx or Iris is not certainly off, it stops and tells
  you; `--anyway` goes on without them.
- After the last call (battery nearly empty) any ready Noob switches off without
  waiting for the others.
- A message follows when the power is back.
