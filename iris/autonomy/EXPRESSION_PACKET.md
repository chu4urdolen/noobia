# Iris's expression and tool memory on Neo

Iris agreed over local Nexus chat (Forge #5626 and reply) to a reversible
agent update. Tom requested the repair. Aria attends install and verification
after independent review. This is a one-file overlay with no service restart.
The worker starts a fresh agent for each job. No hardware commands during install.

Run `noobia-test common/autonomy/agent/test_agent.py` and
`python3 iris/autonomy/build_expression_packet.py` on Nexus. Check the pins.

* Stage `iris/private/expression-staging/iris-expression-v1-5781ca2e1761`
* MANIFEST.json SHA-256 `5781ca2e176155dd0d189e2b007fd303b309f514d83d1a1dadd864a1714d182d`
* home/iris/noobia/autonomy/agent/agent.py mode 0644
* Before `b21cadb0dbb4682de2d4fdb36d3b8fdc2e104f63e830925338c9b9a3803acdbc`
* After `cad9c52cecd45831b39bd8d672365188a1356d38ac9c88250d65352039c70a77`

Use the pinned Neo SSH tunnel as iris. Check the worker is active, idle,
the destination resolves literally, space is available, and the previous hash
matches. Transfer the stage into a new private directory on Neo. Check both
hashes there. Use the existing packet tool with its own new state directory
to avoid overlap with the original harness and reply filter receipts.

```sh
apply=$HOME/.local/state/noobia/broker-stage/packet_apply.py
state=$HOME/.local/state/noobia/packet-apply-expression
stage=$HOME/.local/state/noobia/iris-expression-v1-5781ca2e1761
python3 "$apply" --state "$state" install "$stage/MANIFEST.json" --from "$stage" --root /
sha256sum "$HOME/noobia/autonomy/agent/agent.py"
python3 "$apply" --state "$state" list
systemctl --user is-active iris-agent-worker.service
```

Expect replaced, the after hash, installed, active. Check a normal turn for
remembered tools and successful completion. Disable by rolling back while
idle with `python3 "$apply" --state "$state" rollback iris-expression-v1 --root /`.
Verify restored, before hash and active worker. Roll this overlay back first
if removing older packets. Local autonomy stop remains
`/home/iris/iris-noobia/autonomy/disable`.
