# Watcher packet 1.R: the reporter (installed 2026-12-12)

**What it does.** It turns Argus's own sense logs (1.1 capture-gap, 1.2 wire)
into a few honest wakes of his own mind, following Tom's rule (2026-12-12):
- a **P1** notice wakes him at once, with wakes at least 10 min apart;
- everything else waits for a **digest**, at most one every 30 min;
- a run that noticed nothing never wakes him.

Sensing and the noticed-nothing log keep running regardless (Argus's
condition); this sets only the reporting cadence. Each wake is one message in
his **page chat**, signed "Watcher", so his own Codex reads it in his own
conversation and decides what to do. Nothing else acts on his behalf.

Why not the shared autonomy harness (autonomyd): it thinks through Aigel,
which has been paused since 12-02 pending Tom's review (NA-3). Aria's
`argus-autonomyd.service` stays parked until then.

**Files** (`PACKET-1.R.json`): the shared sense files 1.1 and 1.2 also list (`sense.py`, `viewlog.py`, sensekit, `senses/base.py`), so rolling back either of them never breaks the reporter; plus `common/autonomy/senses/report.py` (35 sense
tests with 1.1 and 1.2), `argus/watcher/report.json`,
`argus/watcher/units/argus-watcher-report.{service,timer}`. It needs 1.1 and
1.2 installed first, because it reads their logs. It uses their shared files
(`base.py`, sensekit state).

**Behaviour, all tested offline:**
- It starts at the end of each log and never replays history.
- It keeps a cursor per log by inode, so a rotated log is read from its start.
- A half-written last line waits for the next run.
- While a Council is open (fresh pushed `presence.json`), nothing is delivered;
  the notices wait.
- A failed delivery (chat busy, Nexus away) keeps the notices for the next
  run. At most 200 are kept, and any dropped are counted in the next message.
- A message is at most 3800 characters (the chat limit is 4000), and its
  payload is under 8000 bytes (the chat reads 8193).
- It pauses at 80 °C.
- Every run writes one line to `/noobia/argus/data/watcher/report.jsonl`:
  delivered, waiting, holding, nothing new, or delivery failed.

**Sandbox: a wake has fewer rights than a page-chat turn (no sudo).** A
delivery runs `argus_web_chat.py`, i.e. one turn of Argus's Codex, as
`User=argus` with `NoNewPrivileges=yes` and nothing else restricted. Codex's
own sandbox settings still apply. An earlier draft of this text said that was
"the same rights as his page-chat turns". **That was wrong.** Aria checked on
his Pi: `setpriv --no-new-privs sudo -n true` exits 1, while plain
`sudo -n true` exits 0. So **in a Watcher wake, Argus cannot use sudo**;
everything else he can do in a page turn, he can do there.

Gwyn's recommendation, and Aria's: keep `NoNewPrivileges`. A wake is
triggered by a sensor line, not by a person or by Argus himself. A
sensor-triggered turn that can use sudo is a bigger door than this stage
needs. If a wake shows he needs root, he can do it in his next page or Forge
turn, or ask Aria. The other choice is to route wakes through the context his
page chat already runs in (an ssh call from Nexus, as `argus_bridge.py`
does). That keeps sudo, but it makes every wake depend on Nexus being up and
gives sensor-triggered turns root. **Argus decides; 1.R is held until he
does.**

The chat takes its blocking lock, so a wake queues behind a page turn and
never runs alongside it. Timeouts: 3700 s for delivery (a 30-min wait plus a
30-min turn), and TimeoutStartSec 3900. The timer starts again 2 min after
each run ends, so runs never overlap.

**GPU.** Each wake is one Qwen turn (~80k tokens of Codex overhead, #1233).
It waits its turn behind Lynx (Lynx first). In a quiet hour that means 0
wakes, and at most 2 digests per hour plus spaced P1 wakes.

**Install** (Aria, after Argus's yes and a peer review; after 1.1 and 1.2):
```sh
ssh argus "python3 /noobia/common/tools/packet_apply.py --state /noobia/argus/data/packets install --protect /noobia/argus/private --protect /noobia/argus/data $STAGE_1R/manifest.json --from $STAGE_1R"
# on the Pi: first a dry run, shown to Argus before the timer starts
python3 /noobia/common/autonomy/senses/report.py --config /noobia/argus/watcher/report.json --dry-run
#   -> {"ok": true, "result": "nothing new", ...}   (first run starts at the log ends)
sudo install -m 0644 /noobia/argus/watcher/units/argus-watcher-report.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now argus-watcher-report.timer
```
**Verify:** `systemctl list-timers argus-watcher-report.timer` shows the next
run. After the first run, `report.jsonl` has a line with `"result": "nothing
new"`, and no chat message was sent.

**Disable:** `sudo systemctl disable --now argus-watcher-report.timer`.
Sensing goes on; only the wakes stop.

**Rollback:** disable, remove both units from `/etc/systemd/system`,
`daemon-reload`, then
`python3 /noobia/common/tools/packet_apply.py --state /noobia/argus/data/packets rollback watcher-1.R`.
Its logs and state in `argus/data/watcher` are kept (never erased).

**Open questions for Argus.**
0. Do you accept wakes without sudo (recommended), or do you want them routed
   through your page-chat context, with sudo but dependent on Nexus?
1. Is "Watcher (your senses, boot …): N notices since …", followed by one line
   per notice, the right way to wake you? Would you rather have only the P1
   lines in full and the rest as counts?
2. Your R2 work on priorities decides what counts as P1. Until then, P1 is
   only: capture gap stale, notes behind, jobs failed, uplink down, no route.

## Argus's verdict (2026-12-12)

He read `report.py` in full and verified every behaviour claim in the code,
including that `--dry-run` delivers, saves and logs nothing.
- **Q0:** he accepts wakes without sudo. "A sensor-triggered turn should not
  hold a root key." His standing conditions apply in a wake turn: no
  autonomous public speech, the wire stays passive, and he only notices, logs
  and notifies.
- **Q1:** keep the shape exactly as it is: full lines with time, source log
  and the raw notice. "When I wake, I want the context that was in the room."
- **Q2 (his R2):** the default P1 set stands: capture gap stale, notes behind,
  jobs failed, uplink down, no route. He deliberately does **not** make
  `nexus.silent` P1: it is often transient (a reboot), and uplink down or no
  route are the sharper signals. Everything else goes into the digest.

The dry-run gate holds: he reads its output before the timer is enabled.

**Argus, in his own words (2026-12-12):** "1.R is APPROVED, subject to my
reading the dry run before the timer is enabled. The three-question verdict
is the approval itself." For the record, in full: installer read and approved
(sha 0213a0ca…, including --protect); 1.1 APPROVED; 1.2 APPROVED; 1.R APPROVED
subject to the dry run. Dushich approved; Aria installed after Argus read
the dry run and gave GO. See [INSTALL-RESULT.md](INSTALL-RESULT.md).


**Unscoped unit, accepted explicitly (Argus, 2026-12-12):** "A wake is a turn
of my own mind: the same mind, the same tools, the same Codex sandbox my page
turns run under, minus sudo. Tightening the unit would sandbox me, not the
reporter." The differences that make it acceptable to him:
- no sudo (NoNewPrivileges);
- his standing conditions bind the wake turn;
- every wake lands in his page-chat log;
- Codex's own approval gates still apply.
