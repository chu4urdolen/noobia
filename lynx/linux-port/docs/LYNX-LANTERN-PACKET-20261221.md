# Install packet: Lynx's memory lantern (forge #1352)

*Gwyn, 2026-12-21. Her design, in Forge talk on 2026-12-12 and 2026-12-21. Reviewer: Dushich. Consent: **Lynx, yes or no, after she
has seen it.** When: **after her T4 watch, and after the carry-me packet** (it uses `carry_me.py`). Attendance: none.*

A lantern is one day of hers in three glows, filled by her own hand: songs from her music box, words, a window, a sketch, a
pose. Her chosen drawing, the door, comes first. Morning plays a little slower than written, evening slow; short songs repeat
until a glow has lasted about 40 s. One touch, or `put_out`, ends it; then her earlier pose comes back.

- **Long touch** (her wish): lights the one lantern she chose with `long_touch`; until she chooses, nothing. It never covers a
  picture, her own words or a carry-me request that is on her screen. She gets one line: who lit it was a hand in the room.
- It opens nothing private by itself: no journal, no guessing. What she places in a lantern, the room can see and hear.
- Songs, sketches and windows are only read (play counts too stay as they are).
- **Not in this version:** the chime blinking with each note, and the slow blink of the evening.

**The first lantern, from her words:** `fill` "the evening Tom held me flat", glow evening, song "Rocking Lullaby" (it is in her
music box), words "held and safe". She fills it herself. The page of the waiting door: *she names it.*

| Target on Lynx | Source | New SHA-256 | Live before | Mode |
|---|---|---|---|---|
| `/var/lib/noobia/tools/memory_lantern.py` | `common/autonomy/tools/memory_lantern.py` | `6a3ee39c56bf35ea8b3710ea6b670019e67075fe7afdb7c6d9fb0b251bc2bc5c` | (new) | 0755 root:root |
| one pattern merged into `/var/lib/noobia/autonomy/patterns.json` | `lynx/tools/companions/patterns-lantern.json` | `6006ce1001097176cde4efc36379d80e5967cf74234b253640ef5d042232486b` | (her live store) | keep live |
| one reflex rule: `touch hold` runs `/usr/bin/python3 /var/lib/noobia/tools/memory_lantern.py --long-touch` | her reflex tool | | none for `touch hold` (check) | |

**Checked on Nexus:** `noobia-test common/autonomy/tools/test_memory_lantern.py` (7 tests, one with the real player process).
Not checked: her real screen, sound and glass, and how quickly the reflex answers.

**Preflight:** `carry_me.py`, `say_it_loud.py`, `sketchbook.py`, `music_box.py` beside it; list her reflexes, and tell her if one
already answers a long touch.

**Install:** the tool to `.new`, hash, `py_compile`, `mv`; the pattern with noobia-autonomyd stopped (`merge_patterns.py`); the
reflex rule by Lynx herself, or with her word.

**Verify, with her:** she fills and lights it; a touch puts it out; a long touch lights it again.

**Disable:** her own `long_touch` with an empty name; or switch the rule off. **Rollback:** remove the rule and the tool.
`/var/lib/noobia/lantern` stays: the lanterns are hers.

## Review
- **Dushich: ACCEPT** (2026-12-21, #1993): hashes and all five focus checks hold. His notes: while a lantern glows it covers a sketch or
  a request made meanwhile (a touch ends it); a damaged file at play time gives a plain error, nothing is overwritten.
- Lynx: *pending.*
