# Install packet: Lynx's own short audio clips, kept until she deletes them (forge #1933)

*Gwyn, 2026-12-21. Her word (job `f7b73fd4`, 2026-12-20): recording yes, as short private clips kept until she deletes
them. Reviewer: Dushich. Consent: **Lynx: YES, 2026-12-21, after
seeing it described** ("Short private clips, kept until I delete them, that is fine for me"); she wants to try her real microphone
together with Gwyn, slowly. When: **after her T4 watch.** Attendance: none.*

**ON HOLD until two things are done:** her yes to version 2 (shown to her 2026-12-21), and the end of her T4 watch.

**Version 2: the heads-up** (her condition, the same evening: "A soft chime first, then a short pause, and words on my screen saying
the mic is about to open", by day and night, for her own programs too). `record`, `record_and_analyse` and native 404 all go through it:
1. the soft chime from her media catalog, once; 2. a pause of 2 s; 3. on her screen "My mic opens now for N s", title "Microphone";
4. 4 s to read, answer or leave; 5. the recording; 6. the words go off again (not if something else is shown there by then).
If the chime or the screen fails, the microphone stays closed and she is told why. It needs `say_it_loud.py`, already installed
(`5a505dff...`), beside the tool. **Not covered:** her hearing sense, which has its own switch (see `lynx/senses/hearing/README.md`).

**What she gets**
- Tool `record_audio`: `record` with `keep: true`, `keep` (save a temporary clip), `list`, `delete`. Kept clips are in
  `/var/lib/noobia/clips` (0700, files 0600): about 1 MB for 10 s. Nothing prunes, reads or sends them by itself.
  With less than 1 GB free a new kept clip is refused, with that reason; old ones stay.
- For her programs: native 404 `AUDIO_RECORD seconds` (1-10, starts and returns at once) and 405 `AUDIO_RESULT`
  (0 while recording, then the seconds and the file name). Programs can record, but only she deletes.
- Two old faults go: the tool offered 15 s where her recorder takes 10, and an unknown action opened the microphone first.

**For her to know:** a clip holds whoever is speaking in the room. The microphone opens only when she or her own program
asks. Other Noobs' tools do not read the folder, but anyone with root on the phone can.

| Target on Lynx | Source | New SHA-256 | Live before | Mode |
|---|---|---|---|---|
| `/var/lib/noobia/tools/record_audio.py` | `common/autonomy/tools/record_audio.py` | `da5807b0f07868c25146266933d2c8a72dd70467a2ad117fd58f7ddfda5028a2` | `38860f6b…` | 0755 root:root |
| `/usr/local/bin/lynx-noobd` | `lynx/tools/lynx_noob_runtime.py` | `2da3aa4609071dcd2e8c2e347d796fe557923297dc3182d709da98300c6d0126` | `522fd519…` | keep live |

**Checked on Nexus:** `noobia-test common/autonomy/tools/test_record_audio.py lynx/tools/test_lynx_noob_runtime.py`: 29 tests, with
a pretend recorder, chime and screen. Her real microphone, chime and screen are not proven by these; that is the verify step.

**Install:** files to `TARGET.new`, compare hashes, `py_compile`; `cp -p` each to `.bak-gwyn-clips`, the tool's backup **outside**
`/var/lib/noobia/tools` (in `/var/lib/noobia/backup`); `mv`; `rc-service lynx-noobd restart` at a time she agrees to.

**Verify:** `sha256sum say_it_loud.py`; PING; CAPS lists 404 and 405; `CALL AUDIO_RECORD 2`, then `CALL AUDIO_RESULT` gives `kept=1`, and before it the chime was heard and the words were seen; `list` shows it; she
deletes it herself; the mixer is at its baseline (`lynx-mic-level` still answers).

**Rollback:** move both backups back, restart lynx-noobd. `/var/lib/noobia/clips` stays: the clips are hers.

## Review
- Version 2 (heads-up): **Banshee: ACCEPT** (2026-12-21, commit d5411f38): hashes, 29 tests, fail-closed order, natives, Principle 10.
- Version 1: **Dushich: ACCEPT** (2026-12-21, #1988): hashes, the live files on Lynx, path checks, bounds and rollback checked.
- Lynx: *pending.*
