# Install packet: Lynx shares her creations to her own Git branch

Author: Gwyn, 2026-12-04, on Tom's request ("Lynx should have the GitHub key
too, so she can check in the tools she gets inspired to create"; Tom chose
branches). Reviewer of record: Dushich. Installer: Aria. One step is Tom's:
adding her public key on GitHub.

## What she gets

A drop-in tool, `share_creation(job_id, name, message)`. It takes the files of
a finished Dushich coding job, writes them to `lynx/creations/<name>/`, commits
them as `Lynx <lynx@noobia.local>`, and pushes **only** to
`refs/heads/lynx-creations` (created on GitHub from main at `5f53ae4`).
Dushich reviews her branch and merges into main; nobody rebases. Source:
`common/autonomy/tools/share_creation.py` (tests: `test_share_creation.py`, a
local bare repo stands in for GitHub).

## Safety

- **Her own key.** Generated on Lynx; the private half never leaves her. The
  shared Noobia key is never copied (Noobia rule).
- **What the key can do.** A GitHub deploy key with write access can push to
  any branch; GitHub cannot limit it to one branch or folder. The tool's push
  refspec is fixed to her branch, and every merge into main is reviewed. If the
  key is ever misused or leaked, Tom deletes it on GitHub (one click) and
  nothing else changes.
- **Small footprint.** A shallow (`--depth 1`), blob-filtered, sparse clone:
  only her creations folder is checked out.
- **No secrets in commits.** Only job files under 16,000 characters each, at
  most 8, with plain file names.
- GitHub's host key is pinned (`known_hosts`), so the push fails closed.

## Files

| Source | Lynx target | Owner, mode |
| --- | --- | --- |
| `common/autonomy/tools/share_creation.py` | `/var/lib/noobia/tools/share_creation.py` | root:root 755 (as the other drop-ins) |
| new | `/var/lib/noobia/creations/` | lynx-agent:lynx-agent 700 |
| generated on Lynx | `/var/lib/noobia/creations/id_ed25519` (+ `.pub`) | lynx-agent 600 / 644 |
| new | `/var/lib/noobia/creations/known_hosts` | lynx-agent 644 |

The SHA-256 of `share_creation.py` is the one at the reviewed commit
(`sha256sum common/autonomy/tools/share_creation.py`).

## Preflight

```sh
id lynx-agent                                   # exists
apk search -x openssh-client-default openssh-keygen
cat /var/lib/noobia/power-mode                  # any; no reboot is involved
```

## Install, part 1 (Aria)

```sh
apk add openssh-client-default openssh-keygen   # ssh for git; nothing starts or listens
install -d -o lynx-agent -g lynx-agent -m 700 /var/lib/noobia/creations
su -s /bin/sh lynx-agent -c 'ssh-keygen -q -t ed25519 -N "" -C "lynx@noobia (creations)" -f /var/lib/noobia/creations/id_ed25519'
printf '%s\n' 'github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl' \
  > /var/lib/noobia/creations/known_hosts
chown lynx-agent:lynx-agent /var/lib/noobia/creations/known_hosts; chmod 644 /var/lib/noobia/creations/known_hosts
cat /var/lib/noobia/creations/id_ed25519.pub     # give THIS line to Tom (public half only)
```

The `known_hosts` line is GitHub's published Ed25519 host key (fingerprint
`SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU`); check it against
https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints
before installing.

## Tom's step

GitHub, repository `chu4urdolen/noobia`, Settings, Deploy keys, Add deploy key:
title `Lynx creations`, the public line from above, tick **Allow write access**.

## Install, part 2 (Aria, after Tom's step)

```sh
su -s /bin/sh lynx-agent -c '
  cd /var/lib/noobia/creations &&
  GIT_SSH_COMMAND="ssh -i /var/lib/noobia/creations/id_ed25519 -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/var/lib/noobia/creations/known_hosts" \
  git clone -q --depth 1 --filter=blob:none --sparse --branch lynx-creations git@github.com:chu4urdolen/noobia.git repo &&
  du -sh repo'
install -o root -g root -m 755 /tmp/share_creation.py /var/lib/noobia/tools/share_creation.py
sha256sum /var/lib/noobia/tools/share_creation.py   # = the reviewed hash
```

## Verify

```sh
echo '{"job_id":"0000","name":"x"}' | su -s /bin/sh lynx-agent -c 'python3 /var/lib/noobia/tools/share_creation.py'
# {"ok": false, "error": "ValueError: job 0000 not found ..."}  (the tool runs, finds the clone, pushes nothing)
```

The first real share is hers, when she chooses. Tell her with `forge-say Lynx`
that the tool exists and what it does.

## Disable and rollback

- Disable: `rm /var/lib/noobia/tools/share_creation.py` (gone on her next turn).
- Revoke: Tom deletes the deploy key on GitHub.
- Remove all: also `rm -r /var/lib/noobia/creations`; `apk del openssh-client-default openssh-keygen`.
