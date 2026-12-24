# Nexus delivery to Rose on Syra · R25

The [outgoing packet](SYRA.md) is the earlier sender-only step at 8819c22d.
This update runs on Nexus. Aria operates the presence service after peer
review and Gwyn's confirmation that Tom is clear and R25 is verified on Syra.

## Preflight

From the repository root, confirm the prior revision is recoverable and
`systemctl --user is-active noobia-forge-presence.service` reports active.
Run `noobia-test common/forge_talk rose/forge_talk` and check these files with
`sed -n '/^~~~text$/,/^~~~$/p' common/forge_talk/SYRA-INBOX.md | sed '1d;$d' | sha256sum -c`.
Keep the tracked modes from 773104a9 (0644 for forge_outbox.py and
test_forge_talk.py, 0755 for the other four).

~~~text
a8dda660eac8653a7c97810fb71defc58802e28ef601b17aceaede5ae892e8b0  common/dushich/mcp.py
52138e08bf2044fdee7e773f90a20a2ff9593df2dd7eb51a2a85efce003ded0e  common/forge_talk/forge_outbox.py
47c4a5a9db853ec4bcb07403f61f682a32fdc09f7f7f5e73017a50aecece86d3  common/forge_talk/forge_say.py
c704fdadc08d6d793cca36822b2f479e84997d55578e9e30b2880283ee9cd5aa  common/forge_talk/forge_talk.py
009b83a1e388036daf82357016e0796e1bbffcbd0492e300252f3c87f4f87ab5  common/forge_talk/presence_service.py
5cc8a746e689934b007b61cb6c82c99351ef764ea15c4cecef61f944fbabf4ed  common/forge_talk/test_forge_talk.py
~~~

## Install and verify

The Nexus CLI reads the checkout on each invocation. Restart the retry worker
with `systemctl --user restart noobia-forge-presence.service`. Existing MCP
servers pick up their new tool descriptions at next launch. Check the unit
is active and run the following from the root after the first presence poll.
The expected result is True for both machine reachability and mailbox detection.

```sh
PYTHONPATH=common/forge_talk python3 -B -c 'import forge_talk as f; m = f.read_presence()["machines"]["syra"]; print(m["online"], m["inbox"])'
```

The check uses the presence snapshot. Offline tests exercise delivery against
a temporary mailbox. No chat restart or test letter is needed on Syra.

## Disable and roll back

Stop the user service for an immediate halt to background retries. This also
suspends presence for everyone. Revert the Nexus inbox commit on main after
checking for overlapping work, then start the user service again. Verify active
status and a fresh snapshot without the inbox flag. Keep both databases.
Pending messages wait on Nexus until the inbox route returns.
