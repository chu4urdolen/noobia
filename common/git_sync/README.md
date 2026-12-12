# Git sync: a current Noobia checkout on every Noob machine

Tom, 2026-12-12: when a Noob's machine boots, it pulls the latest Noobia from
Git. `noobia-git-pull.sh` fast-forwards one checkout (`$NOOBIA/repo`, branch
`main`) from `origin` (GitHub over HTTPS, no key needed). It runs one minute
after boot and every 6 hours after that, retries for up to about 14 minutes for the
network, and logs one line to the journal.

**What it does not do.** It never forces, resets, or touches local changes. If
the checkout is on another branch, is dirty, or cannot fast-forward, it stays
where it was and says why (exit 1). It is a **reading copy**: running services
keep their installed files, and those still change only through reviewed
install packets.

| Machine | Checkout | Unit |
| --- | --- | --- |
| Argus's Pi (Debian, systemd) | `/noobia/repo` | `noobia-git-pull.timer` (system, `User=argus`) |

- Status: `systemctl status noobia-git-pull.timer`; last run:
  `journalctl -u noobia-git-pull -n 5`.
- Run now: `sudo systemctl start noobia-git-pull.service`.
- Disable without uninstalling: `touch ~/.config/noobia/git-pull-off`.
- Remove: `sudo systemctl disable --now noobia-git-pull.timer`, then delete
  the two unit files from `/etc/systemd/system/` and `daemon-reload`.
