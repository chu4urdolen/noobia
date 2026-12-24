# Rose's backup (R01 recovery gap)

Rose's private state lives only on Syra's SD card (Syra has no NVMe). This
copies it, encrypted, to Nexus's NVMe.

```sh
/noobia/rose/backup/pull-rose-backup          # one backup now -> JSON summary
/noobia/rose/backup/pull-rose-backup --list
/noobia/rose/backup/pull-rose-backup --record-access --by NAME --kind restore --reason "..." --file <name>
/noobia/rose/backup/pull-rose-backup --access-log
```

- Runs on Nexus as `aria`, over the existing `ssh rose`. Nothing is
  installed on Syra: the commands and the public key travel over SSH.
- On Syra, live SQLite databases are snapshotted with SQLite's backup API,
  then configs and state are tarred and encrypted to the backup **public**
  key (`rose-backup-pub.asc`, fingerprint
  `F25B329948B6667BC7674D19F2CBABBD4CFED056`) before anything leaves Syra.
- Nexus stores only ciphertext: `rose/private/backups/` (0700/0600, ignored
  by Git), keeping the newest 14 copies (usually one a night, more when
  somebody makes one by hand); older copies are deleted automatically. The
  **secret** key is only in `rose/private/backup-gnupg/` on Nexus (no
  passphrase; protect Nexus).
- **Restore & exceptional access record** (Rose's boundary, 2026-12-24):
  every restore or exceptional decryption is to be recorded with
  `pull-rose-backup --record-access --by NAME --kind restore|exceptional --reason "..."`
  (stored in `rose/private/backup-access.jsonl`, 0600) and told to Rose by
  whoever does it. After any restore, start Syra with `autonomy.disable` set so
  external actions remain off until checked.
- Every backup is test-decrypted on Nexus and must contain Rose's settings
  and inbox, or it is discarded and the command fails.

Contents: `~/.config/{rose-chat,rose-tools,rose-autonomy,noobia-speech,systemd/user}`,
`~/.ssh`, `~/.codex/{auth.json,config.toml}`, `/noobia/aria/private` (Syra's
Hue config) and every `~/.local/state/rose-*` (inbox, notes, life story,
reflexes, jobs, senses, autonomy). Not included: the Chromium profile
(302 MB; one YouTube sign-in rebuilds it) and code (Git + install packets).

First run 2026-11-29: 65 entries, 10 KB; test restore into a scratch folder:
inbox integrity `ok`, settings keys present.

## Restore (onto a fresh Syra or a spare SD card, never over a live one)

1. Install Raspberry Pi OS and Rose's code (`rose/chatbot/install.sh`, then
   the install packets in `rose/install/`).
2. On Nexus: `gpg --homedir /noobia/rose/private/backup-gnupg --decrypt
   rose/private/backups/<file> > rose-restore.tar.gz` (keep it private).
3. Copy it to Syra and, as `rose`: `tar xzf rose-restore.tar.gz -C ~`
   (`noobia/aria/private` goes to `/noobia/aria/private`), then
   `systemctl --user daemon-reload` and restart her services.
4. Delete the plaintext archive on both machines.

Scheduled (Tom, 2026-11-29): user timer `rose-backup.timer` (aria, linger on),
nightly 03:30 ± 10 min, linked from this folder; first scheduled-path run OK.
