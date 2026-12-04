# Bring up a second autonomous Noob offline

This is the T1 reuse check. Use a temporary v2 `noob.json`; no device or
service is changed by the probe. The worked example is a hypothetical Noob
named Moth (`test_reuse.py`). A real installation still needs a reviewed
packet, its own hardware readers and tool policy, and the Noob's consent.

1. **Identity and home.** Set `version: 2`, `name`, `home`, `agents_md`,
   `memory.seed`, `senses`, and the tool directory in one `noob.json`. Keep
   private keys outside Git. Set `NOOB_CONFIG` to the file while testing.
2. **Routes.** Name `brain`, `aigel`, and other services with the contact book
   (`Nexus:PORT` or `local:PORT`). Specify key paths and verify `Noob.load()`
   resolves the routes. An absent route or backend must fail clearly; it must
   never pick up Lynx's IP or key.
3. **Perception and policy.** Give the Noob a view log, host-specific adapter,
   prioritizer sources, event priorities, power guards, kill switch, and state
   directory. Use synthetic sense lines to check parsing, priority, trigger,
   and queue behavior. A Noob's priority write must not change the shared
   `event_priorities.json`.
4. **Continuity and initiative.** In temporary databases, capture an event,
   create a reflex, seed memory, write a journal entry, and inspect the stream
   log path. IDs, authors, headings, and storage must carry this Noob's name.
   Check that pattern seeds are scoped to their host, including when a second
   Noob shares the database.
5. **Run the probe.** From `/noobia`:

   ```sh
   PYTHONPATH=/noobia/common/autonomy:/noobia python3 -m unittest common.autonomy.test_reuse -q
   ```

   Then run the affected common modules and the Noob's own hardware tests.
   Review the source grep for `lynx` as well: examples, tests, historical
   comments, and the lazy Bayer camera plug-in are deliberate; an executable
   fallback to Lynx's identity, path, key, IP, or tool is a failure.

## T1 result, 2026-12-04

Moth's profile, host-scoped event and reflex IDs, journal title, Aigel host,
stream log path, priority isolation, and two-host pattern seed isolation pass
offline. The old Lynx capability benchmark now lives in `lynx/tools/bench/`.
Common `route.py` has no implicit backend, and memory consolidation requires
an explicit memory directory and optional SSH connection. No claim is made
about a second physical Noob: its readers, policy, keys, and installation are
separate work.

Live Lynx still runs installed copies. Migrating her sensekit, agent adapter,
reflex tool, stream logger, and memory code follows reviewed H6 packets in
`PLACEMENT.md`; source cleanup does not deploy them.
