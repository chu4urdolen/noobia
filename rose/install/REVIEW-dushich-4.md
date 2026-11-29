# Review 4 — R04-senses packet + autonomy fixes (10abee6)
Dushich, 2026-11-29. Read-only; packet.sh NOT executed.

## (1) commit 10abee6
- views.py: re-anchor after 3 consecutive journalctl non-zero exits (plain and
  tagged readers, independent counters), logged on stderr; success resets the
  counter. Matches the Syra systemd-257 finding (foreign/stale cursor exits 0,
  malformed exits 1). Correct.
- autonomyd.py: `defer_save` set only when an event store exists; view
  position saved after capture; capture failures logged with count (G1 fixed).
  Without an event store or without `events.retain_days`, nothing changes:
  `defer_save` unset -> views.py saves as before; `_retain_s` is None and
  `_maybe_prune()` returns immediately (autonomyd.py:265-267). Lynx
  unchanged: only rose's autonomy.json sets retain_days (30).
- events.py prune(): simple `DELETE ... WHERE created_at < ?`, bounded, called
  at most hourly, errors logged not raised. Fine.
- Tests: `python3 -m unittest discover -s common/autonomy -p "test_*.py"`
  -> "Ran 182 tests ... OK".

Minor (LOW, views.py:222-223): if `journalctl` is entirely unavailable or
times out, `subprocess.run` raises and the failure counter is never touched;
the follower then waits forever with no stderr message. Bounded and
pre-existing in spirit; consider counting exceptions too.

## (2) R04 packet ships pinned 8a06714
- packet.sh sources()/install_() stage only `git archive $PIN` output
  (PIN=8a06714, overridable via env) and hash-check against MANIFEST.sha256
  before staging and again on Syra. Rollback and preflight present.
- Archive check (run):
  `git archive 8a06714 -- $(git show 8a06714:.../FILES) rose/install/r04-senses | tar tf - | wc -l` -> 45 entries
  (27 FILES + 3 packet files + 15 dirs).
- Extracted archive to a temp dir: `sha256sum -c --quiet MANIFEST.sha256` ->
  all 30 entries OK; every FILES path present in the archive.
  MANIFEST covers the 27 FILES plus autonomy.json and both .service units;
  MANIFEST.sha256 itself is not in the manifest (self-hash, correct).

## Earlier findings
- G1 (swallowed capture failures): resolved — now logged (autonomyd.py:257-260).
- R1 (malformed cursor silences follower): resolved — 3-failure re-anchor + log.
- R2 (position advanced before capture): resolved — defer_save ordering.

## R04 VERDICT: APPROVE
Findings: 1 LOW (views.py:256-257 timeout/exception path uncounted toward re-anchor).
