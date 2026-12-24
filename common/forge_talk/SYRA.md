# Syra on Nexus · Council 6, 1d

Nexus operator present for both restarts. Confirm peer acceptance and the agreed
machine checks and tested backups. This packet runs on Nexus only. Syra gets boot checks and a sender-only mailbox over pinned SSH. Nexus pushes
presence and delivery receipts and collects Rose's outgoing messages. It leaves
her units, shared files, incoming letter route and wake queue alone. Rose
decides when to introduce herself.

## Preflight

From the repository root check the manifest below with
`sed -n '/^~~~text$/,/^~~~$/p' common/forge_talk/SYRA.md | sed '1d;$d' | sha256sum -c`.
Tracked modes match 1f8f40df08ebd546cef72ca86772711f2a5a7a4b, new profile 0644.
Check both units below are active, `wakecheck check rose` reports a pause
and zero problems, and `git check-ignore rose/private/config-snapshots/test` succeeds.
Check there are no unrelated edits to either service. Run
`noobia-test common/forge_talk common/wakecheck common/config_snapshot common/nexus_web`.

~~~text
116495f924a3f3482090b8e297bdfa0e74a19c0ce1176e0b56db53cb7a42c9dd  common/CONTACT-BOOK.md
4537259b75fa38cc51616717de97b7d832a23dc699de8967553e5f51f94c1f3d  common/config_snapshot/README.md
cdc573921a3cb0e971109927d7ff3ead691858ea60e7b9ba369d1c3e24c4d5c9  common/config_snapshot/config_snapshot.py
16d06f6e87b582f54b7eb570567e66a856f416c22ced45b61bfe49bca9c63481  common/config_snapshot/test_config_snapshot.py
e1fe69ceaf580aeec14c29add56294e24951319cce45fb2d1f8cb362ad6337ba  common/forge_talk/forge_talk.py
d2e89df7ba6120fa7f64ca24e7c0afa08547c5ffe8db6eab815afb4b397b0031  common/forge_talk/live_contacts.py
461d14078bd39d60dbabd27ecb1d505946252afa1af40bee781818f7499c7dd2  common/forge_talk/presence_service.py
90d98baf33b0486cab2f8394fa51b0bec48fe01ae93ec07f55f8b67e67acc28d  common/forge_talk/test_forge_talk.py
3923b004945083960a8cefa9af227d75d21073a06e44715bfd6e7c43b9e2cd3b  common/nexus_web/presence.py
e875f7debe9de6c72718cdda02e70e1cb9281ef9da219409de0acadb52e0ed35  common/nexus_web/test_nexus_web.py
915b321249de29858ddeea1ede96828f774801296bb0f5b3fcd1c18c633d16c1  common/wakecheck/look.py
ab3ddf8190f5fccb350c9cfd2d00bfd81afa5579909ac9bc666019d0e4c06bdb  common/wakecheck/test_wakecheck.py
203eb83b6146664a9442405619dc4586b19646ac156cff28af77c1054a32b00f  common/wakecheck/wakecheck.py
80954ff082dc794a6b418033626907e791ad549639b0a9ba8da8f0de6c5b5ae5  common/config_snapshot/profiles/rose.json
~~~

## Apply and verify

1. Run `noobia-config-snapshot rose snapshot`, then `noobia-config-snapshot rose drill`
   and `noobia-config-snapshot rose diff`. Expect five verified files and no drift.
   A failed drill stops deployment. No timer is added.
2. Run `systemctl --user restart noobia-forge-presence.service` and check active.
   Within two minutes verify Syra in the live contacts and the Rose row in
   `wakecheck status` (phase ok, paused at boot check). Check her pause directly. On Syra check the age of
   `~/.local/state/noobia/forge-talk/presence.json` is under 120 seconds,
   `me` is Rose and `rose` is absent from `noobs`. Confirm the timestamp advances
   again without sending a test message.
3. Run `sudo -n systemctl restart nexus_web.service`. Check active and the Nexus page
   in a browser. Expect Syra reachable under Rose with no invitation to chat.
   An unverified or stale answer means unknown. A deliberate pause is healthy. In the boot report, `resting: true` means
   resting by her own wish (`autonomy.rest`). Either stop sets `paused: true`.
   Unit failures still count while paused.

## Disable and rollback

Stop using the manual profile to disable snapshots. Keep prior copies private.
For a failed check or withdrawal, revert just the affected commits newest first on Nexus
with `git revert --no-edit COMMIT` after inspecting intervening edits. Resolve
overlap with the holder first. Restart the affected Nexus units as above,
verify both active and the previous contact and wake checks working.
The state cache may retain a historical boot report. Never restore files onto
Syra for this rollback.
