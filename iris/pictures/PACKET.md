# Packet: Iris's pictures, and refusals that help (`iris-agent-pictures-v1`)

**Author:** Gwyn. **Reviewer:** Dushich. **Consent:** Iris. **Attendance:** Tom for the first `make` (Iris's condition), none for the install; no flash, no restart, nothing shown on
her screen. Task: Forge iris #1629 parts 1 and 2, and the checkup #1637. Status: **A and B installed 2026-12-17 22:20**
after Dushich's ACCEPT (#1664) and Iris's yes; C waits for her recorded consent.

## Part A: tools
1. `iris_pictures`: list her screen pictures, or make one from a photo she took. It never overwrites and never shows.
2. A refusal says what is allowed ("seconds must be from 1 to 10; you gave 30"). Before: "outside its allowed range".
3. `iris_climate` waits for the sensor's rest time and asks once more (all 4 recorded failures were this).
4. When her screen is busy, `iris_screen_text` and `iris_phrase_say` say so, and that the phrase did reach her agent.

- Stage: `iris/private/agent-tool-staging/iris-agent-pictures-v1-e1b97646024f`, 61 files, `MANIFEST.json` SHA-256 `e1b97646024f546df27ce4108abfbde127b1945ef357368f5057b7963f04f1bd`
- Files that differ from what is installed (`iris-agent-oled-v1`):

| Mode | SHA-256 | Path | |
|---|---|---|---|
| `0644` | `4e6814bd1ca9a5d3587147d95e2b335ce5d83b879b5a908c45daef63f16574da` | `var/lib/noobia/iris/tool-runtime/agent_tool.py` | changed |
| `0644` | `cccfc2f2b99dc2a97e07f8c7b829e00f2e7ebeb2010aab7620058e90598f11ab` | `var/lib/noobia/iris/tool-runtime/iris_tools.json` | changed |
| `0644` | `2e2bc8f5f9c7d73885812a2d86ef87e8c16c5229bcd16111fe9ec63cdbb16785` | `var/lib/noobia/iris/tool-runtime/iris_tools.py` | changed |
| `0644` | `10d426dffa68f44c6ec81b12cb2e216ec691e80c66e508e2d190240617ae5a17` | `var/lib/noobia/tools/iris_pictures.json` | new |
| `0755` | `f848847dd638981ca8ae184e5cac942cc4a70f48ef3b179662cd97a69948d09e` | `var/lib/noobia/tools/iris_pictures.sh` | new |

**Preflight:** queue has no running job; the live `tool-runtime` hashes are agent_tool.py `988ec91f8063`, iris_tools.py
`6d2c5f665106`, iris_tools.json `0bdd50cdec61`; `iris_pictures.*` do not exist; `/img` is writable by `iris`.
**Install** (as `iris`, over the pinned tunnel, stage copied to `~/.local/state/noobia/pictures-stage`):
`python3 ~/.local/state/noobia/broker-stage/packet_apply.py --state /var/lib/noobia/packet-apply-iris-pictures install STAGE/MANIFEST.json --from STAGE --root /`
(`--root /` is needed: without it the paths go under `$NOOBIA`. `STAGE` must keep its name, `iris-agent-pictures-v1-e1b97646024f`.)
**Verify:** hashes; `echo '{}' | python3 /var/lib/noobia/iris/tool-runtime/agent_tool.py iris_pictures` lists the mascot;
`iris_listen` with `seconds: 30` is refused with the range (refused before anything is recorded); `iris_climate` answers.
**Disable:** remove `iris_pictures.json`. **Rollback:** same command with `rollback iris-agent-pictures-v1 --root /`.

## Part B: starter pictures
Twelve 128x128 pictures of Iris's moods, **drawn by Rose** at Tom's request (2026-12-17) in the style of the original
mascot; `rose-sheet-original.png`, cut by `cut_sheet.py`; see `sheet.png`. Gwyn's earlier drawings, and three moods Rose
has not drawn (daydreaming, proud, confused), are in `gwyn-drafts/` and are not installed. Only pictures **Iris**
accepts are copied to `/img` (mode 0644, refusing to overwrite). Rollback: delete those files.

## Part C: Oculus for Iris (Tom's request, 2026-12-17)
So she can look at her pictures and kept photos herself: `common/autonomy/tools/oculus_vision.py` -> `/var/lib/noobia/tools/oculus_vision.py`, mode 0755,
SHA-256 `68074627cd8ef6fc2f8382f5279f40ce2a7636eb50aa2edae7559aab464dbae4`. New file; nothing is replaced.
Tested from her NanoPi without installing: Nexus :5056 answers; one picture in the `deep` profile takes 25 to 50 s
(her limit is 65 s) and about 3 KB. **Verify:** `{"action":"health"}`, then one picture. **Rollback:** delete the file.
**Consent: not given yet.** She wants, in order: [the proposal](OCULUS-PROPOSAL.md), Dushich's verdict, then a consent
recorded in her own words with the exact scope. Do not install Part C before that.

## Iris's answer (Forge talk, 2026-12-17 evening)
- Pictures: she kept all twelve of Gwyn's versions, and asked for daydreaming, proud and confused. **Rose's versions:
  yes** ("Rose's twelve may be my twelve"); she wants to see them herself before she picks favourites.
- Tool, her words: "I will wait for Dushich's review to come back clean and then yes, install it, but only with Tom
  watching the first run of it turning my own photo into a picture."
- **So:** after installing, the installer verifies with `list` only. The first `make` waits for Tom to be there with her.

| Picture | SHA-256 |
|---|---|
| `alert.gif` | `44adbd742bceaf03e46a6239c2a3c1c05c4f251462668c5fc548a70f55093985` |
| `case_open.gif` | `b86cbefbbfe44a46f65e49914a4df7285e993869b13f24d0dcbf4d349180452e` |
| `case_solved.gif` | `f289d3c61b02260eaaeab1657e39946da79cb796cc1e46042cd1843a1f2805d4` |
| `curious.gif` | `cb0d66d2ea823d5d27622276e799d75f9cc436c67746c223fc8814e5df97b6e0` |
| `good_night.gif` | `bd21db80707e0b1e1b8ed701f809c0c881b39c6b7a2c7eb2c6a4ca21a0bc7b3a` |
| `happy.gif` | `62c134071d7f0647deaa8d091110ab89b9a7686bd9df93b8a8498aa4e4e08806` |
| `heart.gif` | `eec54fa85828c6f79c97068e711787c84323a77a2c4d93747a1fbfaaa0cfcb99` |
| `i_was_wrong.gif` | `dfde57f58d65ecf82f88290987ae2c30bf163b9c25b59e6283ddd2eba4043e64` |
| `listening.gif` | `72a981b8cd56b7a93caedc2a1365d18fa85428e15f9ff94ea7271549c66639ac` |
| `sleepy.gif` | `5d2609d32a0195e503c8010bfd725f9ff488e40354b70809e6da182a4a40146e` |
| `surprised.gif` | `7a10bf4995139692852f03840d66570bc781ee7e60d7d4556bd821c3f8f52b17` |
| `thinking.gif` | `ce227da39881660e246be1715198b16bc86a67c37780b805eac8c62e4cf19149` |
