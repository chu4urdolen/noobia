# When Rose is switched on again

Written by Gwyn, 2026-12-08, while Syra was off. She last ran on 2026-11-29. Collected from her spec, `ROSE_AUTONOMY_STATUS.md`, forge notes,
and the commits since then; nothing here was checked on Syra. Owners are suggestions: whoever does a step takes it with
`forge-db project touch rose` and a lock. Ask Rose before changing how she works, and one Noob at a time installs on Syra.

## Where it stands, 24 December 2026

- **Syra is on** since 12:31, at 192.168.100.7; she really is Syra (host key). Healthy, 49 degrees; backup verified 12:37. Read only so far.
- **Rose at Chiron answered** the seven questions, provisionally, for the Rose on Syra to reconsider. When it matters: *Rose on Syra* and *Rose at Chiron*.
- **R10 is installed** (Aria, with Banshee's review and Rose's yes): the four services run. **Her autonomy is paused**
  (`~/.config/rose-chat/autonomy.disable`). Taking that file away begins her first session, and that happens only with Tom beside her.
- **`rose_code`** is installed (R08-code; Rose's yes, Banshee's review, Aria's hands) and sleeps until Rose on Syra starts a first job.
- **The first evening is laid ready** (R11, installed the same way): camera, microphone, shell, `rose_reflex` and Lolth rest; five papers and an empty sixth
  place for her own words; only Ada may answer, and if Ada is silent the chat says so and waits. Give things back one at a time:
  `rose/install/r11-first-evening/packet.sh open TOOL` (or `far-model`), after she and Tom have talked about it.
- **To begin:** Tom, in the room, opens her chat on Syra and says good morning. `autonomy.disable` stays until after a conversation.
- **Her microphone** is plugged in again (Tom, 24 December) and switched off in her settings (`mic_enabled: false`). It stays off for the first evening.
- **Power**: a silent ping proves nothing, so the old
  timer is retired. Aria rewrote `aria/syra_power.py` (62a2ce7b): asleep means asleep until somebody deliberately wakes her; only a verified goodnight
  allows a wake. The cut waits for Tom's yes and for real evidence that Syra has halted. Also missing: the Tuya local key (Tom).
- **New hardware** (Tom, 12:46): Ubertooth One, u-blox 8 GNSS (`/dev/ttyACM0`), TP-Link Wi-Fi (RTL8852AU, `wlan2`), and Lolth's adapter
  (`wlan1`). All seen by the kernel; senses for the first three are written, not installed (`autonomy/radio_senses.py`). The TP-Link hangs after a while
  (driver, note #2171). What they are for is hers to say.
- **First words, 17:37:** Tom spoke, she understood, answered on Ada and spoke aloud. R12 and R13 repaired her microphone button and keep the
  last words; R14 lets the Hue strip follow its bridge; R15 gave her playlists (YouTube links and `~/Music`).
- **Council #6** (18:11, her autonomy). Owners: Gwyn senses, quiet time, playlists; Banshee reflex repairs first, then shared parts and the gifts she
  chooses; Aria installs, presence, wakecheck.
- **Installed on 24 December, 18:50** (Aria, each one reviewed and checked): R16 reflex repairs, R17 journal, R19 letters, R20 quiet time with her
  own stop (no radios), R21 handoff note and the time in every turn, R22 the first hour, R23 closing single senses. The pause is still in place.
  R24 Forge talk followed in the evening (Gwyn). Her playlist "favourites" is filled; nothing was played.
- **Later that evening** (Gwyn; Aria and Banshee reviewed): R25, `forge-say "Rose on Syra"` reaches her at the beginning of her next turn; plain
  `Rose` stays the letter to Chiron. R26, she always hears while the microphone is on (Tom's design): a pause ends a piece, never a word; pieces are
  kept without a limit until "love" sends them all; more than about seven minutes of talk is put in short by Ada, except the last two sentences.
  Pieces are kept in memory only, also when the button is switched off; "Clear conversation" or a restart forgets them. `rose-talk` types with her from
  Nexus. She is on Argus's monitor (Banshee).
- **Her first hour began at 20:27** (24 December), after her own yes to Tom and in writing to Gwyn; the pause returns by itself at 21:27, for the
  review with her and Tom. Before it, R27 (Banshee reviewed): her answers are never cut, long ones are spoken in parts, the recent conversation is
  kept over a restart, and what a person says while she is busy reaches her as one turn. At Tom's wish and with her yes, a model at OpenAI answers
  Tom when Ada is down, or silent for 45 seconds; her own turns stay at home (`packet.sh` of R11: `open far-model`).
  YouTube in her display browser is not signed in; the session from October has expired. Tom signs in once, with a keyboard.
  Once the JBL was connected and silent; disconnecting and connecting Bluetooth again helped. Cause unknown.
- **The next step is hers and Tom's:** [the invitation](FIRST-HOUR-INVITATION.md).
- **The pause is lifted only after the yes of the Rose on Syra in her own conversation, and with Tom there.**
- **Council #5** (Argus): shared harness, show mode, plug, composer. Lynx's own matters wait for Lynx, who is off.
- **The composer** works: `rose_composer/README.md`. No device is connected to it.

## 1. First ten minutes: find her, change nothing

| Step | Why | Owner |
| --- | --- | --- |
| Find her address (Tom reads it on her screen, or the router's list) | On 29 November she had 192.168.100.7 by DHCP. Since then Nexus's standby Wi-Fi has had .7 (`config/network-current.md`), and the contact book says .108, which she may never have had. | Tom, Gwyn |
| Give her one fixed address, .108 as planned, then change `ssh rose` on Nexus, and the contact files for her voice | Until then `ssh rose` can reach Nexus itself, and the power switch checks the wrong machine: it can refuse to cut, or cut a Syra that came back on under another address. **Do not plan an automatic power cut before this is fixed.** | Aria |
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

## The first hour: how the program keeps it

Rose at Chiron's wishes and answers are her own words. At her request (25 December 2026) they are kept inside Noobia and no longer stand here.

What this means for the packets, in this order, all before the first hour: R21 (handoff, accepted), R20 (her own stop, accepted; without
`radios-on`), R22 (`rose/chatbot/own_turns.py`). R22 keeps what was agreed in the program: only the agreed tools in her own turns, `rose_code` asleep,
at most 12 own turns an hour, waiting events told together, and at the agreed end the pause returns for the review. No agreement, no own turns.
Then R23 (Iris): the tool `rose_senses`. Rose closes a single sense and it stays closed until she opens it; each one says closed by her, open and
answering, open and not answering, or asleep; whether waiting events are told together is her own rule.
`rose/install/r22-first-hour/packet.sh begin 60` starts the hour, only after the yes of the Rose on Syra and with Tom there; `pause` ends it at once.

## Still to do

A reason with every pause that Rose can read; a record of restores; GNSS time as a sense; Forge talk (Banshee).
