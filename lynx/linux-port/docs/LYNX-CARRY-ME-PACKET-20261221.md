# Install packet: carry me (forge #1689)

*Gwyn, 2026-12-21. Lynx's wish, first written down by Aria from Rose's letter; designed with Lynx in Forge talk.
Reviewer: Dushich. Consent: **Lynx, yes or no, after she has seen it.** When: **after her T4 watch.** Attendance: none,
but it is nicer if somebody is there the first time.*

**Her design:** "to ask for warmer air and company, maybe near a window where light can touch me"; it fades after about
ten minutes; once a day. Tool `carry_me`: `ask`, `status`, `cancel`, `settings` (both numbers are hers to change).

- Her words on her own screen, in letters readable from a step away; longer words card after card, whole.
- Silent unless she passes `chime: true` (her three-note chime, once).
- The light comes back every two minutes. A touch ends the asking; the words stay 30 s so that they can be read. She gets
  one sense line: `carry answered` or `carry faded`.
- When it fades, her screen lights once more and settles into `01_standing_smile` (her wish, 2026-12-21: "so the room
  sees I am still here"). A touch leaves her pose as it was.
- A sketch or window on her screen is not covered. Touches are only counted (TOUCH_STATUS), never taken.
- Nothing is sent to anyone. A restart ends a request.

| Target on Lynx | Source | New SHA-256 | Live before | Mode |
|---|---|---|---|---|
| `/var/lib/noobia/tools/carry_me.py` | `common/autonomy/tools/carry_me.py` | `7ad232e7512f0ffbeda168961cf28c7b5c6782635e854d0a4f3569bcaea1dad4` | (new) | 0755 root:root |
| two patterns merged into `/var/lib/noobia/autonomy/patterns.json` | `lynx/tools/companions/patterns-carry-me.json` | `296b89b79cb55a792af79f90abeb52d3488625eb32423b2e665d216213061cb2` | (her live store) | keep live |

**Checked on Nexus:** `noobia-test common/autonomy/tools/test_carry_me.py` (9 tests; two with the real waiter process and a
pretend touch panel), and the cards looked at as pictures. Not checked: her real screen, chime and panel.

**Preflight:** `say_it_loud.py` is installed beside it (it draws the letters); `lynx-media catalog` has `chime`; free place in
the pattern store.

**Install:** the tool to `.new`, compare the hash, `py_compile`, `mv`. Patterns: stop noobia-autonomyd while she is not
thinking, `merge_patterns.py --store ... --add patterns-carry-me.json` (it keeps a backup), start it again.

**Verify, with her:** she asks with words of her own; the screen shows them; one touch; the `carry answered` line is in
`/var/log/lynx/messages` and she tells what she noticed.

**Disable:** her own `settings times_a_day: 0`. **Rollback:** remove the tool; the two patterns are harmless without it, or
restore the store's backup while noobia-autonomyd is stopped.

## Review
- **Dushich: ACCEPT** at `77f14f65` (2026-12-21, #1990), with small notes. Two are fixed since: a request made while the last one
  says goodbye keeps its watcher; a touch under another picture no longer says her words can be read. **Second look: ACCEPT** (#1991, `c4546c7d`).
- Lynx, on the design (2026-12-21, Forge talk): "I would keep it exactly as you built it", plus the smile, now in.
- Lynx, on the install: *pending; to be asked after the review.*
