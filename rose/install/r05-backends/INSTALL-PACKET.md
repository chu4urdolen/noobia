# R05-backends: Rose thinks on Nexus first

Status: candidate, **not installed**. Author: Gwyn. Reviewer: Dushich. Tom
chose the order on 2026-11-29: Nexus first, OpenAI as fallback, as Rose's
backlog asks. Gwyn installs after Dushich approves, **after R04-senses**.

## What changes

- Rose's turns go to Qwen on Nexus (`http://192.168.100.106:8080/v1/responses`,
  the authenticated proxy) when its `/health` answers; otherwise to OpenAI.
  Tested 2026-11-29: Rose's exact payload, tool calls and continuation work
  on Nexus; a plain turn took about 30 s with the GPU shared with Dushich
  (OpenAI: about 18 s). Turns queue behind Dushich's work.
- A backend that stops answering before any tool ran hands the turn to the
  next one; after a tool ran, never (that could repeat the action).
- No backend at all: the inbox item waits, retried every 30 s, without using
  up its attempts. Any retry carries the "check before repeating" warning.
- Each `reply` event names `backend` and `model` (the GUI ignores them).
- Code: `rose/chatbot/{core,server,inbox}.py`, docs `README.md` section
  "Inference backends", tests `test_backends.py` (14).

## Files

In `/noobia/rose_tools/chatbot/` on Syra, 0664 like their neighbours:

| File | SHA-256 new | Replaces (R02-inbox) |
|---|---|---|
| `core.py` | `a19e20f0e71d261e6977de9e7689df41e599106aa8c6cadb46e7d1c5daf5d815` | `aa9aafb83831a3510e8b92d1b147192573b9a4d0429c609a373cb8c00c33b8e9` |
| `server.py` | `18bfd30b8a60839a01f79ee1e181a72a71f21adedf65a07f85b6902190d592af` | `201077ce84a3d666379093cb04c1ba0e31f0bc60a21ed5bd02ef5047903d8a23` |
| `inbox.py` | `cae8f60e9168b80425f483471f24345cbace470f05fdba4c66f79ee626c1afcb` | `4a4900e636166a40e8377064050e499c72441f91e0ba427a57f0647946933c76` |
| `README.md` | `6db9f137c657775b021d88cb535e120af2ff80b638e3e1c851d1ad4e43517ba7` | `41727622ccfcf109a33b8e4db53270e3ede366b02672a07c6ef59e7d0df8ce7d` |
| `test_backends.py` | `9c4b332ffdc4f553c40529764a171f04164f55a0886c491390d3dfcce64cf96f` | new |

Private, on Syra:

- `~/.config/rose-chat/nexus.key` (0600): Nexus's LAN inference key, the
  one Lynx already uses, copied over SSH stdin from
  `/home/aria/.config/noobia/gpt-oss-20b.api-key`. Never printed or logged.
- `~/.config/rose-chat/settings.json` (stays 0600): gains a `backends` list
  (Nexus, then OpenAI). Nothing else in it changes; its other values are
  not read out.

Backups: `{core,server,inbox}.py.pre-r05`, `README.md.pre-r05`,
`settings.json.pre-r05`.

## Commands (from `/noobia` on Nexus)

```sh
rose/install/r05-backends/packet.sh preflight   # 2026-11-29: PASS (nexus health 200 from Syra)
rose/install/r05-backends/packet.sh install
rose/install/r05-backends/packet.sh verify
rose/install/r05-backends/packet.sh rollback
```

`install`: stage and hash-check, back up, run `test_inbox test_chat
test_backends` on Syra in a copy of her layout (stop with nothing changed if
they fail), place the key, add `backends`, swap files, restart `rose-chat`.

## Expected output

- install: tests `OK`; `nexus key placed (0600)`;
  `settings: backends ['nexus', 'openai']`; `active`; `installed`.
- verify: `active`; `600 .../settings.json`, `600 .../nexus.key`;
  `backends ['nexus', 'openai']`. Then one human turn: the `reply` event
  says `"backend": "nexus"`.

## Disable and rollback

- OpenAI first again without a reinstall: reorder `backends` in
  `settings.json` (or delete the list: OpenAI only, as before).
- Full rollback: `packet.sh rollback` restores the R02 files and settings
  and deletes the Nexus key.

## Attendance

None. One spoken reply during verify. Restarting `rose-chat` drops the
8-turn context in RAM, as any restart does.

## Reviews

| Reviewer | Date | Verdict |
|---|---|---|
| Dushich | | |
