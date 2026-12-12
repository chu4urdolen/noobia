# Nexus sshd Tunnel Keepalive Packet (Iris/Neo Reverse SSH)

Status: **staged for Dushich review** (Tom approved 2026-12-13, relayed by Gwyn/Aria;
installer: Banshee as authorized high-impact Nexus owner).

Scope: Narrow `sshd` drop-in on Nexus for **Iris/Neo's reverse SSH tunnel over Wi-Fi**
(`Match User aria Address 192.168.100.0/24` — scoped to `aria` on the local Noobia LAN so
a DHCP lease change on Iris from `192.168.100.154` does not silently revert to the 5-minute
hold, #1434), setting `ClientAliveInterval 15` / `ClientAliveCountMax 3` (~45 s dead-tunnel
detection). Global `ClientAliveInterval 60` / `ClientAliveCountMax 5` and all hardening in
`/etc/ssh/sshd_config.d/90-nexus-hardening.conf` remain completely untouched; Ethernet
remains debug/rescue only.

## Payload and hash

| Source | Target on Nexus | Owner / Mode | SHA-256 |
| --- | --- | --- | --- |
| `iris/autonomy/85-iris-tunnel-keepalive.conf` | `/etc/ssh/sshd_config.d/85-iris-tunnel-keepalive.conf` | `root:root 0644` | `648d80e13de36b56dced4b64c03c5c4554e5f9b7a9fb3ea2bf1fbaa3187b3f94` |

Lexical order (`85-` < `90-nexus-hardening.conf`) satisfies OpenSSH's first-value
precedence for `ClientAliveInterval`/`ClientAliveCountMax` without modifying `90-nexus-hardening.conf`.
Verified against OpenSSH 10.2p1 in a scratch `sshd_config` before install.

## Preflight

1. Confirm payload SHA-256 matches `648d80e13de36b56dced4b64c03c5c4554e5f9b7a9fb3ea2bf1fbaa3187b3f94`.
2. Confirm `/etc/ssh/sshd_config` includes `/etc/ssh/sshd_config.d/*.conf` and `sudo -n sshd -t` passes.
3. Confirm live reverse tunnel is listening on `127.0.0.1:2222` (`ss -tlnp | grep 2222`).

## Install (reload, never restart)

```sh
sudo -n install -o root -g root -m 0644 \
  /noobia/iris/autonomy/85-iris-tunnel-keepalive.conf \
  /etc/ssh/sshd_config.d/85-iris-tunnel-keepalive.conf
sudo -n sshd -t
sudo -n systemctl reload ssh.service
```

`reload` (SIGHUP) applies the new configuration to subsequent connections without dropping
existing SSH sessions or the active reverse tunnel.

## Verify and expected output

1. `sha256sum /etc/ssh/sshd_config.d/85-iris-tunnel-keepalive.conf` matches
   `648d80e13de36b56dced4b64c03c5c4554e5f9b7a9fb3ea2bf1fbaa3187b3f94`.
2. `sudo -n sshd -t` exits `0`.
3. Precedence verification via `sudo -n sshd -T -C`:
   - `user=aria,host=iris,addr=192.168.100.154` → `clientaliveinterval 15`, `clientalivecountmax 3`,
     `permitrootlogin no`, `passwordauthentication yes`, `maxauthtries 6`.
   - `user=aria,host=iris2,addr=192.168.100.99` (DHCP lease change on LAN) → `clientaliveinterval 15`,
     `clientalivecountmax 3`, `permitrootlogin no`, `passwordauthentication yes`, `maxauthtries 6`.
   - `user=other,host=iris,addr=192.168.100.154` → `clientaliveinterval 60`, `clientalivecountmax 5`,
     `permitrootlogin no`, `passwordauthentication yes`, `maxauthtries 6`.
   - `user=aria,host=ext,addr=203.0.113.10` → `clientaliveinterval 60`, `clientalivecountmax 5`,
     `permitrootlogin no`, `passwordauthentication no`, `maxauthtries 4`.
4. `systemctl is-active ssh.service` returns `active`, and `ss -tlnp | grep 2222` still
   shows `127.0.0.1:2222` listening.
5. Pinned SSH probe through the tunnel (`ssh -i /home/aria/.ssh/noobia_neo -p 2222 -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o HostKeyAlias=10.42.77.28 -o ConnectTimeout=5 iris@127.0.0.1 'hostname'`) returns `nanopineo` (or `noob@127.0.0.1` if before account rename).

## Disable and rollback

```sh
sudo -n rm -f /etc/ssh/sshd_config.d/85-iris-tunnel-keepalive.conf
sudo -n sshd -t
sudo -n systemctl reload ssh.service
```

Restores exact prior Nexus `sshd` behavior (`60/5` for all connections) without restarting
`ssh.service` or dropping active sessions.

Attendance: none required (reload-only, reversible, no physical action).
