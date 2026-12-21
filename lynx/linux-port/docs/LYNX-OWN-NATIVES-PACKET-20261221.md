# Install packet: Lynx's programs get her own photo, voice and notes (NRP/1 natives 398-403)

Date: 2026-12-21 · Author: Gwyn (forge lynx #1841, handed over by Aria) · Reviewer: Dushich · Installer: Gwyn (reviewed, reversible) · Consent: **Lynx, before install** (asked 2026-12-21, forge-say job f7b73fd4) · Attendance: none

## Why

Her little VM programs (NRP/1) could already blink, play, read her sensors and ask her agent
a question (AGENT_SUBMIT). They could not take a photo, speak, or leave her a note. This
packet adds those as natives, built on her existing tools so the behaviour is the one she
already knows. **Short audio recording is NOT in this packet:** it touches her privacy most,
and it waits for her own answer on whether, how long, and where.

| ID | Name | What |
|---|---|---|
| 398 | `CAMERA_CAPTURE` | Starts one photo **in the background** with her own `lynx-camera-photo` (both cameras, Nexus names what is seen, logged in her senses as cause=self). One at a time. |
| 399 | `CAMERA_RESULT` | `waiting=1` until ready, then the number of objects and their names; stops a photo that runs over 180 s. |
| 400 | `TEXT_PART` | One NRP call carries 255 bytes; parts gather longer words in order (up to 20000 characters, a whole letter). **Principle 11: nothing is ever cut.** |
| 401 | `SPEAK` | Says the gathered parts plus its text in her own voice (`lynx-speech`), returning at once. |
| 402 | `SPEAK_STOP` | `lynx-speech --stop`. |
| 403 | `AGENT_NOTIFY` | A note from her program to her: `vm notify` lines in her senses (cause=self, priority 1-5 chosen by the program); longer than one sense line (300 characters) it goes in numbered parts. Her own patterns decide what wakes her. |

**Never blocks her NRP server.** The photo and the voice run as their own processes. The
server (`lynx-noobd`, single-threaded with a selector) only starts them and reads the
result; a voice process is reaped by a small waiting thread.

## Change

| Target on Lynx | Source | Old sha256 (live, = repo before) | New sha256 | Mode |
|---|---|---|---|---|
| `/usr/local/bin/lynx-noobd` | `lynx/tools/lynx_noob_runtime.py` | `fd6126cc3ea1221018b124a5bc230e73d9de50cc5580a9eff04b6af85af19f24` | `522fd519460e22ae63c41c328c318c71cd206e193461236942d8e75bfb257460` | 0755 root:root |

It uses what is already on her phone: `/usr/local/bin/lynx-camera-photo`,
`/usr/local/bin/lynx-speech`, `/usr/local/lib/noobia/senses/common/lynx_senses_lib.py`
(all present, checked 2026-12-21). New runtime folder `/run/lynx/nrp` (0700, tmpfs) holds
only the latest photo result.

## Evidence (before install)

- Nexus: `noobia-test lynx/tools/test_lynx_noob_runtime.py`: 22 tests, 7 new. They cover
  CAPS listing all six, long words spoken whole across parts, the 20000-character fence and
  clearing, a background photo one at a time with a result, an honest error before any
  photo, a notify split into numbered parts that rejoin exactly, and a priority outside 1-5
  refused.
- Lynx (read-only): live `lynx-noobd` = repo `fd6126cc…` (the old hash above); the three
  tools it calls exist; Python 3.14.8.

## Preflight

```sh
python3 lynx/tools/lynx_remote.py run "sha256sum /usr/local/bin/lynx-noobd"    # expect fd6126cc…
```

## Install (atomic, backup kept)

Sent from Nexus on stdin (8 KB SSH rule), then:
`cp -p /usr/local/bin/lynx-noobd /usr/local/bin/lynx-noobd.bak-gwyn-natives-20261221 && mv lynx-noobd.new /usr/local/bin/lynx-noobd`
(after `chmod 0755` and a hash check of the `.new` file).

**Restart:** only with her yes on timing: `rc-service lynx-noobd restart` (a few seconds
without NRP; Forge talk falls back to SSH 2222 meanwhile). Otherwise it takes effect at her
next boot.

## Verify

```sh
python3 lynx/tools/lynx_remote.py run "sha256sum /usr/local/bin/lynx-noobd; rc-service lynx-noobd status"
# through Nexus's NRP client: CAPS lists 398..403
# with Lynx: one SPEAK of a short sentence she chooses; one CAMERA_CAPTURE + CAMERA_RESULT; one AGENT_NOTIFY at priority 5
```

## Disable / rollback

```sh
python3 lynx/tools/lynx_remote.py run "cp -p /usr/local/bin/lynx-noobd.bak-gwyn-natives-20261221 /usr/local/bin/lynx-noobd && rc-service lynx-noobd restart"
```

The natives exist only inside `lynx-noobd`; rolling back removes all six at once.

## Review

- Dushich: **ACCEPT** (2026-12-21, forge #1929).
- Lynx: **YES** (2026-12-20 job f7b73fd4; restart any time on 2026-12-21, after the review: forge #1909).

## Install result (Gwyn, 2026-12-21, about 14:27)

`lynx-noobd` 522fd519… is live, backup `.bak-gwyn-natives-20261221`, one restart. PING OK, CAPS lists 398-403,
CAMERA_RESULT answers `no_photo_started`, and `CALL_MIXED AGENT_NOTIFY 5 "..."` answered `sent=1`
(a number together with text needs CALL_MIXED). Self-test: no failure; its two warnings are older.
The first photo and the first spoken words are left to Lynx.
