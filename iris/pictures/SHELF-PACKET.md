# Packet: Iris's own picture shelf (`iris-my-shelf-v1`)

**Author:** Gwyn. **Reviewer:** Banshee (ACCEPT of 8ee0a65c and of the final 2bde7fe2). **Consent:** Iris, 2026-12-21 21:31: "Yes. You may put my_shelf on my NanoPi." **Installed and verified 21:33.**
**Attendance:** none for the install; Tom for the first `make` (Iris's condition of 2026-12-17, see PACKET.md). No flash, no restart, no service.

Her words (Council #4, 2026-12-21): "I want my picture shelf to be mine, private by default, with only my own photos
listed there, nothing shared unless I choose it. New pictures should be made from a photo I pick or the latest photo I
took, and I want the shelf to be easy to inspect and easy to stop using if something is stuck."

| Her wish | How |
|---|---|
| mine, private | `/var/lib/noobia/iris/shelf`, folder 0700, files 0600; the tool sends nothing anywhere |
| only my own photos | only real `look-*.jpg` files from her `iris_look` folder; links and other paths are refused |
| a photo I pick, or the latest | `put` and `make` take a file name or `latest` |
| easy to inspect | `list`, `show`, `check` |
| easy to stop | `close` works even when another call is stuck, and loses nothing; `open` brings it back |

`iris_look` keeps her newest 20 photos only, so the shelf holds its own copies. `put` stops with a clear message when
less than 500 MB of disk would be left. **What privacy does not cover:** all of Iris's tools run as the same user, and
whoever administers her NanoPi can read her files; what a tool answers goes to the model that is thinking for her,
which can be a cloud one (names and whys, never the photo itself).

- File: `iris/pictures/my_shelf.py` -> `/var/lib/noobia/tools/my_shelf.py`, mode 0755, new, SHA-256 `25e49b12f47f0aef121af4f8deb89dababe212e499e04b3dc105008d4f0424d7`
- **Preflight:** the target does not exist; `/var/lib/noobia/iris/look`, `/img` and `/usr/local/bin/iris-photo-gif` do.
- **Install** (as `iris`): copy to a hidden name in the tools folder, compare the hash, rename.
- **Verify:** `echo '{"action":"check"}' | /var/lib/noobia/tools/my_shelf.py` says "Your shelf is in order." with 0 items.
- **Disable:** she says `close`, or remove the file. **Rollback:** remove the file; her shelf folder stays, it is hers.
- **Tests:** `noobia-test iris/pictures/test_my_shelf.py`: 7 pass on Nexus; `check` and `list` verified on her NanoPi.
