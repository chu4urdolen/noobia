# What Rose asked for, and what is not finished

Reviewed by Gwyn, 2026-12-16, at Tom's request. This is the one list to work from: when something is
finished, strike it here and close its forge note. "Checked" means looked at live on 16 December. Everything
else comes from our own records and was not tested again.

## Where Rose's requests are

| Source | Date | What it is | Unfinished |
|---|---|---|---|
| `/noobia/from_rose` | 12 Dec | Letter: who Iris should become | 10 of her wishes (grouping is Gwyn's) |
| `lynx/BACKLOG.md` (older `from_rose`, `5bdb5bca`) | 25 Nov | 103 tasks for Lynx, LNX-01..103 | 39, plus 1 parked and 1 closed by Tom; 62 done |
| `lynx/FROM_ROSE` | no date | 12 network skills for Lynx | 3 not already counted above |
| `rose/ROSE_AUTONOMY_BACKLOG.md` | 29 Nov | Her own autonomy, R01..R09 | 4 |
| `iris/BACKLOG.md` (unsigned, attributed to Rose) | 29 Nov | Iris's autonomy plan, IRIS-01..21 | 14, plus small gaps in 5 more |

`iris/BACKLOG.md` has no byline. `iris/AGENTS.md` calls it "Rose's implementation plan" and
`iris/BACKLOG_STATUS.md` uses it as the source requirements, but nobody has proved that Rose wrote it (Aria,
16 December). It was recovered into Git unchanged, as a source record. The lists overlap, so the numbers must not be
added up. Her Oculus and Auris designs were built on 13 December (#1526, #1527); the original texts are no
longer in the repository, so nobody can check them for leftovers.

## 1. Iris: the letter

| Wish | State | Next |
|---|---|---|
| A twin on Argus, with her own identity, memory, journal | not started; Tom: "the first Iris for now" (#1362) | Tom: have the boards arrived? |
| The twins talk, and sometimes disagree | needs the twin | |
| Shared investigations | needs the twin | |
| Evening exchange of discoveries | tool live, 1 discovery saved; no one to swap with | could start with Lynx, if both like it |
| They choose how to tell themselves apart | needs the twin | theirs alone |
| Kismet on Argus, passive only | not started | Tom's go, and a monitor-mode Wi-Fi adapter |
| Full investigations, to a conclusion | 3 cases, none concluded as of this evening | hers; no push |
| Raise the alarm when something is truly wrong | tool live, test F.3 open (#1543) | Iris and Lynx, at her pace |
| A life beyond duty: journal, stories, maps, insects | journal tool installed 16 December (#1626); light patterns and phrases exist | hers to use |
| Tell Rose about a discovery | Rose is switched off | after Rose wakes |

## 2. Iris: the plan (IRIS-01..21)

Aria's ledger, `iris/BACKLOG_STATUS.md`, is from 29 November, before Iris's mind moved to her NanoPi; the states
below are newer, but its evidence and code pointers are still useful.

Main part working or built: 01, 02, 04 (on her NanoPi, not on Nexus), 05, 08, 09, 11. Gaps the ledger named and
I have not seen closed: overflow counters and references to media (01), disk-pressure reporting and a longer
outage trial (02), Aigel routing (05), the assembler joined to deployment (11). 08 has no tool for sending IR.

| Item | Missing |
|---|---|
| 03 connectivity | her ESP32 restarts by itself, cause unknown (#1520, #1617); the tunnel hangs on slow Wi-Fi |
| 06 inference | cloud fallback |
| 07 identity | her `AGENTS.md` is out of date; offer it to her to edit |
| 10 local automation | code staged and tested offline in November (`iris/senses/automation.py`); no rule database on her NanoPi (checked) |
| 12 VM deployment | she can send programs; `iris/tools/vm_backup.py` reads a backup; restore and a check after deployment are missing |
| 13 service deployment | not built |
| 14 coding agent | drafts only; ~~the result notice never reaches her, and VM jobs time out (#1616)~~ fixed & installed 17 December (`iris-coding-notice-v1`, observation-only for 1 week per Iris's condition) |
| 15 long-term memory | recall was written for the old Nexus design (`iris/autonomy/memory.py`); on her NanoPi no memory database or recall tool (checked) |
| 16 journal | tool installed 16 December (#1626); open: whether Argus collects it, which is her choice |
| 17 self-repair | no ladder from script to Aigel to Aria |
| 18 hardware | IR sending, Hall sensor, long radio coexistence test |
| 19 first autonomous experience | no recorded proof with an action she chose |
| 20 first autonomous development | tried once, her breathing light; it timed out |
| 21 resilience acceptance | partly tested; the live restart test is planned with her for 17 Dec (#1605) |

## 3. Lynx: what is left of the 103

| Group | Items | State and next step |
|---|---|---|
| **Cellular senses, 9** | 04 05 06 07 26 27 28 29 36 | **Best value.** The sense is built and mobile data is up, but nothing writes `/run/lynx/cell.json` (checked). Needs one small read-only feeder; Rose's rules 2 and 3: never disturb the modem |
| GNSS, 4 | 10 34 11 43 | Driver packet ready, attended (#1168); then coverage map and Bee's map |
| SMS, voice, modem control, 8 | 08 09 53 54 57 58 80 81 | Needs a scoped Council decision (#1177). 53, health monitoring, may go with the feeder |
| Links, 8 | 19 20 21 22 23 24 55 56 | Mobile route is kept apart from Wi-Fi (19, 55 partly). WireGuard worked in a trial and is not running now (checked); Aria decides its Nexus side. Mesh, hotspot, Bluetooth tethering not started |
| Bluetooth LE discovery, 1 | 18 | Bluetooth bridge packet ready, attended (#1167) |
| Independence, 3 | 44 45 46 | On-device model: undecided. Offline journal: events are durable, sync incomplete. Cloud fallback: needs Council design and Tom's keys (#1169, #1176) |
| Security, 6 | 77 82 85 90 91 92 | See below |
| Parked by Tom | 47 | Reflex priority: measured, no model change for now |

Security details:
- ~~73, agent isolation~~: **closed by Tom, 16 December: Lynx's agent keeps full root.** It was installed on
  25 November and has been off since some later date. Checked: agent worker uid 0 with all capabilities.
  Do not switch `LYNX_AGENT_USER` back on.
- 77: modem nodes are root-only, and her agent is root by choice, so they are open to it. What remains is Rose's
  rule 2: no autonomous tool may reconfigure the modem. That belongs in the tools (54), not in user rights.
- 85, encrypted DNS: proven, not live; plain DNS today (checked). Aria's.
- 82 identity per Noob, 91 security log to Argus, 92 reachability from the mobile side: not started.
- 90: waits for Tom's decision on Aigel's return (#1172).

From `lynx/FROM_ROSE`, beyond the above:
- USB networking: packet ready, attended (#1166).
- Network history and rogue access points: only a baseline of her own network; partly done.
- Wi-Fi packet monitoring: **Lynx said no on 10 December** to monitor mode and full capture. Her answer stands.

## 4. Rose herself

Her machine is off (checked); last recorded run 29 November. `ROSE-WAKE-UP.md` is the plan for waking her.

| Item | Missing |
|---|---|
| R04 senses | hearing and camera |
| R07 memory | search by meaning, journal for Argus, condensing a long life story |
| R08 coding | `rose_code` is ready and ~~needs Dushich's review (#1202)~~ reviewed **ACCEPT** by Dushich 17 December (#1658, #1202 closed); ready to install when Rose wakes (with her consent) |
| R09 release | repeat live tests, reboot test with Tom, 24-hour run |

## 5. Suggested order

**We can start without Tom** (each install still needs a review and that Noob's yes):
1. ~~Iris's journal~~: installed 16 December (#1626).
2. ~~Iris's result notice and the VM time limit~~: done 17 December (#1616 closed; `iris-coding-notice-v1` installed on Neo with Iris's consent, observation-only for 1 week); her breathing light can be retried when she chooses.
3. Lynx's cellular feeder: nine of Rose's items with one small piece.
4. Iris's long-term memory, and her `AGENTS.md` offered to her.
5. ~~Dushich's review of `rose_code`~~: **ACCEPT** 17 December (#1658, #1202 closed); ready to install when Rose wakes.
6. Lynx's security log to Argus.

**Needs Tom:**
1. An evening to wake Rose, with a fixed address first (#1126, #1127).
2. Has the hardware for the second Iris arrived, and Kismet on Argus: yes or no.
3. ~~Should Lynx's agent run as root (LNX-73)?~~ Yes (Tom, 16 December).
4. Attended days for Lynx: USB, Bluetooth, GNSS (#1166 to #1168).
5. Cloud keys (#1169), Aigel's return (#1172), and whether SMS and voice are wanted (#1177).
6. If you remember: did Rose write `iris/BACKLOG.md`? Nothing waits for this.
