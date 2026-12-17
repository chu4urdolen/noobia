# Packet: Iris's pictures, and refusals that help (`iris-agent-pictures-v1`)

**Author:** Gwyn. **Reviewer:** Dushich. **Consent:** Iris. **Attendance:** Tom for the first `make` (Iris's condition), none for the install; no flash, no restart, nothing shown on
her screen. Task: Forge iris #1629 parts 1 and 2, and the checkup #1637. Status: **staged, not installed**.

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
`python3 ~/.local/state/noobia/broker-stage/packet_apply.py --state /var/lib/noobia/packet-apply-iris-pictures install STAGE/MANIFEST.json --from STAGE`
**Verify:** hashes; `echo '{}' | python3 /var/lib/noobia/iris/tool-runtime/agent_tool.py iris_pictures` lists the mascot;
`iris_listen` with `seconds: 30` is refused with the range (refused before anything is recorded); `iris_climate` answers.
**Disable:** remove `iris_pictures.json`. **Rollback:** same command with `rollback iris-agent-pictures-v1`.

## Part B: starter pictures
Fifteen 128x128 drawings of her mascot's moods, made by `draw_pictures.py`; see `sheet.png`. Only those **she** accepts,
after Tom has seen them, are copied to `/img` (mode 0644, refusing to overwrite). Rollback: delete those files.

## Iris's answer (Forge talk, 2026-12-17 evening)
- Pictures: she keeps all of the first twelve. She asked for daydreaming, proud and confused; drawn since, she has
  not judged those three yet.
- Tool, her words: "I will wait for Dushich's review to come back clean and then yes, install it, but only with Tom
  watching the first run of it turning my own photo into a picture."
- **So:** after installing, the installer verifies with `list` only. The first `make` waits for Tom to be there with her.

| Picture | SHA-256 |
|---|---|
| `alert.gif` | `6236e2561b3d0db487d108de4f40bf107a4079c547be67edef4e7e33332600a1` |
| `case_open.gif` | `e674d2f8c9a0a174f5c6a96c2af79b1a354cc835067b2fb83926060ec267aafe` |
| `case_solved.gif` | `6ff8f86babbbb153c7c6b5e9c97049e6872dbfa13f291b9cae8db8eaca9014d1` |
| `confused.gif` | `7c9b4887676430e918a2dfb7627069148c1c305fdecb33678e6fdc4b4b42834f` |
| `curious.gif` | `8f0653f01cfb6b1c1f7e8faeca646c85ff632826db89a9c62703b75cd2073d1c` |
| `daydreaming.gif` | `95ae8df8af5aa56595ba5e2de6e768937d1af62a8323206d1441cd7e3addb9c7` |
| `good_night.gif` | `e9b802113e0fe810ed70cfb30ae37f70476a8d10d6aecbc9af8f1223fc0083f8` |
| `happy.gif` | `ee740c601cc511bf5a7c7c697899cc0de62bed3a6736846a561eac40fc32964b` |
| `heart.gif` | `2c5a257996bb0628ef8cf28fc4ba27e5700d23f994393e62b6bb9cf2f9319faa` |
| `i_was_wrong.gif` | `2a561d829a6e188980995801af1eefe59de47becc7eab56c20a044a4819a0a83` |
| `listening.gif` | `0c103b05fa324f143efa19436f4dc8660be9f6989984490b528f865c4338a275` |
| `proud.gif` | `d7621862cf33503d53acc444cbd904154a7ac0a33502c3f8d5ff55ad9f25a5f0` |
| `sleepy.gif` | `6f28fdf3a8b2a88fcfcb168c7acdab8c9a662cc34d3531870b2d512e1bccfbee` |
| `surprised.gif` | `c0ac49a34ec94c6ba73cc29265b2a1972e3af16b71199ae533d40a22ce26df18` |
| `thinking.gif` | `510ab9c4097c9adc7f634a4e6ca040a028598853dcaef86287604f1b002c2778` |
