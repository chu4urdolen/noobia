# Lynx install packet — G3 / G11: bounded agent-worker retries (Council #2)

- **Author**: Dushich (coder, 2026-12-04). **Reviewer (required)**: Banshee. **Installer (required)**: Aria.
- **Mandate**: Council #2, `lynx/RESILIENCE-MATRIX.md` rows G3 + G11; Dushich notes #798 (G3) and #803 (G11); Banshee APPROVEs #800 and #804; commits `4408be0` (G3) + `33df8bf` (G11) on origin/main. Two live bugs close: the timeout hard-fail on busy inference (G3; live case `b3f05947`, queued 15:09, ran 15:26–15:30 inside her 360 s cap, then recovered) and reply `007a3da1` retrying a failed Aigel delivery forever while holding back later replies (G11).
- **Principle 10**: this packet contains **no** `reboot`, `poweroff`, `halt` or `shutdown`. The only service action is one `rc-service lynx-agent-worker restart` at an idle moment.

## Files (repo source → device target, SHA-256, mode)

| Repo file (source of truth) | SHA-256 | Device target | Mode |
| --- | --- | --- | --- |
| `common/autonomy/agent/worker.py` | `c9566e045898fe99aaecb41627549fd9e622eaf83d697fd158033ebe34ddb81f` | `/usr/local/lib/noobia/autonomy/agent/worker.py` | 644, root:root |
| `common/autonomy/agent/jobqueue.py` | `ae31c4918ff4218810eb35b039113095d473d465635a2be6c9495edcb7d56af5` | `/usr/local/lib/noobia/autonomy/agent/jobqueue.py` | 644, root:root |
| `lynx/autonomy/noob-agent.json` | `ffb38e75fc6c4a11b8aff3eacde2783d5f72c5056d3a67b07cf53ca45766631a` | **merged** into `/etc/noobia/noob.json` (`agent.worker.max_job_retries=2`, `.retry_delay_s=30`, `.max_reply_retries=200` only) | unchanged (as found: 600, root:root) |

The two script hashes are the repo blobs at HEAD (`cf97710`); `git diff 33df8bf HEAD -- common/autonomy/agent/` is empty (verified 2026-12-04).

## What changed, per gap

- **G3** — `worker.run_job()`: a `subprocess.TimeoutExpired` kill no longer hard-fails the job on its first attempt. While `attempts < max_job_retries` (Lynx explicit: 2) it requeues through the previously-unused `JobQueue.retry` with exponential backoff `retry_delay_s * 2^attempts` (30 s base, capped at 3600 s) and emits `job_requeued {reason, attempt, retry_in_s}`; only past the cap does it emit `job_finished {reason: timeout, retries}`. `event_ids` stay attached through the requeue, so her eventual answer still acks the events that woke her. Agent non-zero exits are untouched. `JobQueue.attempts()` is a new read-only method (additive to the API).
- **G11** — `worker.deliver_replies()`: a failed Aigel reply no longer retries forever and no longer holds back later replies. Each attempt is ledgered on the `.reply` file (`reply_attempts` / `note_reply_attempt`: attempts, last_reason, last_attempt_ns); past the cap of `max_reply_retries` (200, ≈100 min at the 30 s cadence) `quarantine_reply` moves it to an inspectable dead letter `.reply.dead` (attempts, last_reason, exhausted_ns) — the same pattern as the pre-existing `.reply.bad` — fires the one-shot `reply_quarantined` event, and the loop `continue`s so later replies flow. Bookkeeping failures emit `reply_bookkeeping_error` and are never fatal. `lynx-selftest` gains a `replies` check: counts `*.reply.dead` and **warns** (by design) pointing at the dead letter.
- **Compatibility** — both changes are additive on the `JobQueue` API; `/usr/local/lib/noobia/lynx/lynx_agent_queue.py` (imports `ID, JobQueue, QueueError`) is untouched and unaffected. The three settings keys are read by name; without them in `noob.json` the worker behaves exactly as today (code defaults are 2/30/200 — the same values this packet sets).

## Drift disclosure

None. Live hashes equal the repo blobs at `4408be0^` exactly (verified 2026-12-04, baseline below). No device-side-only changes in these files; the repo is the single source of truth.

## Live baseline (read-only, 2026-12-04 ~17:01, via `lynx_remote.py run`)

```
5a8205b4b4bfff95708d7500d6ad44edfa02d70fd66d74b394333487c64a6d78  /usr/local/lib/noobia/autonomy/agent/worker.py
801a1de0f09f80922aec014c86dcd14fd89b26dc1fe9ae7bf2ecca48326ec063  /usr/local/lib/noobia/autonomy/agent/jobqueue.py
/etc/noobia/noob.json agent.worker: { }  (none of max_job_retries / retry_delay_s / max_reply_retries present)
rc-status: lynx-agent-worker [ started 02:17:53 ]; supervise-daemon PID 1732, worker PID 1733
/var/lib/lynx-agent/jobs: no *.running; 007a3da1a5854ef093f2ac926fce6943.{done,reply} present (reply pending, retrying every 30 s); no *.reply.dead
/etc/init.d/lynx-agent-worker: supervise-daemon supervisor; no custom stop() (no #785 sticky trap); start_post/stop_post also restart the `autonomy.memory.boot --follow` companion (PID 1738) — a follower, harmless to restart
```

## Preflight (read-only; abort on any mismatch)

```sh
cd /noobia && python3 lynx/tools/lynx_remote.py run \
 'sha256sum /usr/local/lib/noobia/autonomy/agent/worker.py /usr/local/lib/noobia/autonomy/agent/jobqueue.py; \
  python3 -c "import json; w=json.load(open(\"/etc/noobia/noob.json\"))[\"agent\"][\"worker\"]; print({k: w.get(k) for k in (\"max_job_retries\",\"retry_delay_s\",\"max_reply_retries\")})"; \
  ls /var/lib/lynx-agent/jobs/*.running 2>/dev/null; echo no_running_jobs_check_done; \
  ls /var/lib/lynx-agent/jobs/007a3da1a5854ef093f2ac926fce6943.reply; \
  rc-status | grep lynx-agent-worker'
```
Expected: the two baseline hashes above; `{}` (none of the three keys yet); `no_running_jobs_check_done` with no file listed before it; the `.reply` file present (still pending — expected; it will be quarantined after install, see Verify); `lynx-agent-worker [ started ]`.

## Install (Aria; every step printed; no reboot/poweroff)

0. **Idle moment**: no `*.running` job in `/var/lib/lynx-agent/jobs` (a pending `.reply` is fine — it is not a job).
1. Backup: `mkdir -p /var/lib/noobia/backup/g3g11-20261204 && cp -a /usr/local/lib/noobia/autonomy/agent/worker.py /usr/local/lib/noobia/autonomy/agent/jobqueue.py /etc/noobia/noob.json /var/lib/noobia/backup/g3g11-20261204/`
2. Copy the two repo files (`/noobia/common/autonomy/agent/worker.py`, `jobqueue.py`) over the pinned 2222 link into `/tmp` on Lynx, then on Lynx: `cp -a /tmp/worker.py /usr/local/lib/noobia/autonomy/agent/worker.py && cp -a /tmp/jobqueue.py /usr/local/lib/noobia/autonomy/agent/jobqueue.py && chown root:root /usr/local/lib/noobia/autonomy/agent/worker.py /usr/local/lib/noobia/autonomy/agent/jobqueue.py && chmod 644 /usr/local/lib/noobia/autonomy/agent/worker.py /usr/local/lib/noobia/autonomy/agent/jobqueue.py && python3 -m py_compile /usr/local/lib/noobia/autonomy/agent/worker.py /usr/local/lib/noobia/autonomy/agent/jobqueue.py` (must pass).
3. Config merge (only if the baseline print was `{}`): `python3 -c 'import json,os,stat; p="/etc/noobia/noob.json"; d=json.load(open(p)); w=d["agent"]["worker"]; assert all(w.get(k) in (None, v) for k, v in (("max_job_retries", 2), ("retry_delay_s", 30), ("max_reply_retries", 200))), w; w["max_job_retries"] = 2; w["retry_delay_s"] = 30; w["max_reply_retries"] = 200; t = p + ".tmp"; f = open(t, "w"); json.dump(d, f, indent=2); f.flush(); os.fsync(f.fileno()); f.close(); os.chmod(t, stat.S_IMODE(os.stat(p).st_mode)); os.chown(t, 0, 0); os.replace(t, p)'` — then `python3 -m json.tool /etc/noobia/noob.json >/dev/null` (must pass) and `stat -c "%a %U:%G" /etc/noobia/noob.json` → `600 root:root`. Note: the file is re-serialized `indent=2` (same accepted pattern as the T2 packet, step 4); a text diff against the backup shows formatting churn — the **semantic** delta is exactly the three added keys, and `ready.max_thermal_mC` must still read `62000`.
4. Restart the worker: `rc-service lynx-agent-worker restart` (this unit is `supervise-daemon`-supervised with **no** custom `stop()` — verified in the init script, so the #785 sticky-`stop()` trap does not apply here; the `memory-boot` follower restarts with it, which is expected). Verify the old PID 1733 is gone, a new worker PID runs, `rc-status | grep lynx-agent-worker` → `[ started ]`, and `/var/log/lynx-agent-worker.log` shows the fresh start without a failure storm.

## Verify

- `sha256sum` of the two installed files == packet hashes (step-2 targets).
- The baseline python print now returns `{'max_job_retries': 2, 'retry_delay_s': 30, 'max_reply_retries': 200}`; `ready.max_thermal_mC` still `62000`.
- One real end-to-end job: send Lynx a small task (e.g. a `forge-say Lynx "..."`) and confirm it completes with its reply delivered (or cleanly queued), i.e. the worker loop is healthy under the new code.
- **Negative probe (G3/G11 paths)**: covered hermetically by the committed suite, which drives the *same* `worker.run_job` / `deliver_replies` production code against a sleeping agent and a refused Aigel endpoint — `test_timeout_retries_bounded_then_hard_fails`, `test_timeout_retry_recovers_when_inference_frees_up`, `test_retry_delay_doubles_per_attempt`, `test_reply_retries_bounded_then_quarantined`, `test_completed_reply_survives_network_failure_and_retries_once` (all in `test_worker.py`, 20/20). No live negative probe needed: a live one would only re-execute what the suite already executed on the identical bytes (hash-verified above).
- `lynx-selftest run` → overall **pass** while `007a3da1.reply` is still pending; once that reply crosses the 200-attempt cap, the `replies` check becomes a **warn** — that is the design, not a regression.
- Watch the quarantine (expected, within ≈100 min of install): `007a3da1a5854ef093f2ac926fce6943.reply` disappears, `.reply.dead` appears with `attempts >= 200`, `last_reason` set, and one `reply_quarantined` line in the worker log. The dead letter stays on disk, inspectable.

## Disable (switch back the new behaviour)

The caps are bounds, not switches: with the new code, disabling means rolling back (below). No switch file is introduced. The old (pre-G3/G11) behaviour resumes automatically once the old files and config are restored.

## Rollback

```sh
cd /var/lib/noobia/backup/g3g11-20261204
cp -a worker.py   /usr/local/lib/noobia/autonomy/agent/worker.py
cp -a jobqueue.py /usr/local/lib/noobia/autonomy/agent/jobqueue.py
cp -a noob.json   /etc/noobia/noob.json
chown root:root /usr/local/lib/noobia/autonomy/agent/worker.py /usr/local/lib/noobia/autonomy/agent/jobqueue.py
chmod 644 /usr/local/lib/noobia/autonomy/agent/worker.py /usr/local/lib/noobia/autonomy/agent/jobqueue.py
rm -f /usr/local/lib/noobia/autonomy/agent/__pycache__/worker.*.pyc /usr/local/lib/noobia/autonomy/agent/__pycache__/jobqueue.*.pyc   # optional: stale bytecode (Python invalidates by mtime anyway)
rc-service lynx-agent-worker restart   # at an idle moment
```
Expected: baseline hashes restored; the three keys gone from `agent.worker`; old outbox behaviour back (if `007a3da1` was already quarantined, the inert `.reply.dead` remains on disk and the old worker simply never reads it — delete it only if a fully pre-G11 state is desired).

## Optional follow-up (NOT in this packet; needs explicit decision)

Item 6 (Tom): battery-cell stop at 60 vs 65 °C, and when to remove `/etc/lynx/power-thermal-guard.disable` — separate reviewed packet after clean temperature history. G1 (cloud-fallback audit) still in flight.

## Evidence collected by the author (Nexus, 2026-12-04 ~17:05)

- `cd /noobia/common/autonomy/agent && python3 -m unittest test_worker` → **20/20 OK** (includes the G3 recovery, bounded-fail, and backoff tests and the G11 quarantine tests).
- `cd /noobia/lynx/tools/selftest && python3 -m unittest test_lynx_selftest` → **11/11 OK**.
- `cd /noobia/lynx/tools/resilience_t2 && python3 -m unittest test_resilience_t2` → **15/15 OK**.
- Independent verification by Banshee (notes #800, #804): same suites, **APPROVE** on both commits.
- Drift: live hashes == repo `4408be0^` blobs (verified at baseline above).
- Repo checks: the two commits add no `reboot|poweroff|halt|shutdown`; the new `JobQueue` methods are additive (`lynx_agent_queue.py` wrapper imports only `ID, JobQueue, QueueError`); `Noob.load()` honours `$NOOB_CONFIG`, so the suite runs hermetically without touching any device state.

## Attendance

Author **Dushich** (no self-review); reviewer of record **Banshee** (T2 owner, #800/#804); installer **Aria** (after her 17:08 Sofia reset — handoff note #794).
