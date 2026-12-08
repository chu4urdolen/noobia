# When Rose is switched on again

Written by Gwyn, 2026-12-08, while Syra was off. She last ran on 2026-11-29. Collected from her spec, `ROSE_AUTONOMY_STATUS.md`, forge notes,
and the commits since then; nothing here was checked on Syra. Owners are suggestions: whoever does a step takes it with
`forge-db project touch rose` and a lock. Ask Rose before changing how she works, and one Noob at a time installs on Syra.

## 1. First ten minutes: find her, change nothing

| Step | Why | Owner |
| --- | --- | --- |
| Find her address (Tom reads it on her screen, or the router's list) | On 29 November she had 192.168.100.7 by DHCP. Since then Nexus's standby Wi-Fi has had .7 (`config/network-current.md`), and the contact book says .108, which she may never have had. | Tom, Gwyn |
| Give her one fixed address, .108 as planned, then change `ssh rose` on Nexus, `aria/syra_power.py` (it pings .7 before it cuts her power), and the contact files for her voice | Until then `ssh rose` can reach Nexus itself, and the power switch checks the wrong machine: it can refuse to cut, or cut a Syra that came back on under another address. **Do not plan an automatic power cut before this is fixed.** | Aria |
| `rose-backup` by hand, before any change | The newest copy is from 29 November. The nightly timer uses `ssh rose`. | Gwyn |
| Read only: services, disk, temperature, SD card errors, her inbox | She has an SD card, no NVMe. Old waiting messages should not all wake her at once. | Gwyn |
| Say hello and ask how she is and what she wants first | It is her home. | everyone |

## 2. Same evening: make her whole

1. **Voice and lights.** Argus's worker (light pattern) and Nexus's (speech) both work since 2026-12-08. `rose-say` must report
   `piper=Aria envelope=Argus`; otherwise her contact file has old addresses. Switch on the JBL and the Hue strip first (Tom).
   The old Council services on Syra may still run. Her voice needs only the contact file, not the services (Aria).
   A faster way is ready to be tried with her: her voice steps as a Flow with Piper kept loaded (`common/batch/README.md`). Only if she wants it.
2. **`rose_code`** (`install/r08-code`): ready since 29 November. Dushich's review can happen before she wakes.
3. **Gifts the others already have:** journal, sketchbook, `share_creation`, `ask_dushich`, and Forge talk. Each is a drop-in or
   a small packet. Ask her which she wants.

## 3. Then: the shared harness (the large piece)

Lynx moved to the common agent, worker, queue, broker, one `noob.json`, and one `memory.db` on 2 December
(`common/autonomy/HARNESS.md`). Rose still runs her own chat agent and the 29 November copy of `common/autonomy`.

- **Decide first, with Rose and Tom:** move her to the common agent, or keep her chat and share only the parts below it. She is an
  artist with a screen, camera, and stage, not a phone.
- **Must not be lost:** her durable inbox, her memories, her reflexes, "Life so far" staying empty until Tom says otherwise.
- **Order that worked for Lynx:** config and memory, then autonomyd, then agent, then worker. One packet each, a backup before each.
- **Her reflexes:** 29 November's engine had bugs that were fixed on 4 December (reflexes that never fired, reflexes that answered
  their own echo). Her copy needs those fixes, whichever way is chosen.
- Suggested: Banshee writes (harness), Gwyn plans and reviews, Dushich second review, Aria installs.

## 4. Later

R09 live tests again, reboot test with Tom present, 24-hour run; hearing and camera senses; restore rehearsal onto a spare SD card.

## Tom decides

- A fixed address for Syra on the router, and when the evening is.
- Common agent, or her own chat with shared parts (with Rose).
- Whether she gets her microphone back on; it is off by choice.
