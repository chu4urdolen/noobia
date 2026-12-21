#!/bin/bash
# Run as root under a private mount namespace: sudo -n unshare -m --propagation private -- ./test_namespace.sh
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1

src=$(cd "$(dirname "$0")" && pwd)
scratch=$(mktemp -d)
prefix="lark-$$"
lynx=$prefix-lynx
nexus=$prefix-nexus
chiron=$prefix-chiron
stranger=$prefix-stranger
trap 'for ns in "$lynx" "$nexus" "$chiron" "$stranger"; do
    ip netns pids "$ns" 2>/dev/null | xargs -r kill 2>/dev/null || true
    ip netns del "$ns" 2>/dev/null || true
done; rm -rf "$scratch"' EXIT

for ns in "$lynx" "$nexus" "$chiron" "$stranger"; do
    ip netns add "$ns"
    ip -n "$ns" link set lo up
done
ip -n "$chiron" link add bridge type bridge
ip -n "$chiron" addr add 198.18.6.1/24 dev bridge
ip -n "$chiron" link set bridge up
connect() {
    local ns=$1 suffix=$2
    ip -n "$chiron" link add "v-$suffix" type veth peer name wan netns "$ns"
    ip -n "$chiron" link set "v-$suffix" master bridge up
    ip -n "$ns" addr add "198.18.6.$suffix/24" dev wan
    ip -n "$ns" link set wan up
}
connect "$lynx" 2
connect "$nexus" 3
connect "$stranger" 4

umask 077
mount -t tmpfs -o mode=0700 tmpfs /etc/wireguard
for name in relay lynx-outer nexus-outer lynx-inner nexus-inner; do
    wg genkey > "$scratch/$name.key"
    wg pubkey < "$scratch/$name.key" > "$scratch/$name.pub"
done
for name in lynx nexus chiron; do mkdir "$scratch/$name" "/etc/wireguard/$name"; done

interface() {
    local key=$1 address=$2 port=$3
    printf '[Interface]\nPrivateKey = %s\nAddress = %s/32\nListenPort = %s\n' \
        "$(cat "$scratch/$key.key")" "$address" "$port"
}
peer() {
    local key=$1 allowed=$2 endpoint=${3:-}
    printf '\n[Peer]\nPublicKey = %s\nAllowedIPs = %s/32\n' "$(cat "$scratch/$key.pub")" "$allowed"
    if [[ -n $endpoint ]]; then printf 'Endpoint = %s\nPersistentKeepalive = 25\n' "$endpoint"; fi
}
{
    interface relay 10.77.240.1 51821
    peer lynx-outer 10.77.240.2
    peer nexus-outer 10.77.240.3
} > "/etc/wireguard/chiron/lark-carrier.conf"

for name in lynx nexus; do
    mine=2 other=3 other_name=nexus
    if [[ $name == nexus ]]; then mine=3 other=2 other_name=lynx; fi
    {
        interface "$name-outer" "10.77.240.$mine" 51821
        peer relay "10.77.240.$other" 198.18.6.1:51821
    } > "/etc/wireguard/$name/lark-carrier.conf"
    {
        interface "$name-inner" "10.77.241.$mine" 51822
        printf 'MTU = 1280\n'
        if [[ $name == lynx ]]; then
            peer "$other_name-inner" "10.77.241.$other" "10.77.240.$other:51822"
        else
            peer "$other_name-inner" "10.77.241.$other"
        fi
    } > "/etc/wireguard/$name/lark-inner.conf"
    cp "$src/peer.nft" "$scratch/$name/peer.nft"
done

run() { ip netns exec "$@"; }
expect_failure() {
    if "$@"; then
        echo "unexpected success: $*" >&2
        exit 1
    fi
}
door() {
    local ns=$1 name=$2
    shift 2
    run "$ns" env LARK_WG_DIR="/etc/wireguard/$name" LARK_CONFIG_DIR="$scratch/$name" LARK_STATE_DIR="$scratch/$name/state" "$src/lark-door" "$@"
}
run "$chiron" sysctl -qw net.ipv4.ip_forward=1
run "$chiron" nft -f "$src/chiron.nft"
run "$chiron" wg-quick up "/etc/wireguard/chiron/lark-carrier.conf"
door "$nexus" nexus on
door "$lynx" lynx boot
expect_failure ip -n "$lynx" link show lark-inner 2>/dev/null
door "$lynx" lynx boot-enable

export FORGE_TALK_STATE="$scratch/forge"
mkdir "$scratch/forge"
python3 -c 'import secrets,sys; print(secrets.token_hex(32))' > "$scratch/forge.key"
run "$nexus" python3 - "$src" "$scratch" <<'PY_RELAY' &
from pathlib import Path
import sys

src, scratch = map(Path, sys.argv[1:])
sys.path.insert(0, str(src))
import forge_lane

def send(sender, target, message):
    with (scratch / "outbound").open("a") as log:
        print(sender, target, message, file=log)
    return {"ok": True, "status": "delivered"}

forge_lane.send = send
with forge_lane.Listener((forge_lane.ADDRESS, forge_lane.PORT), forge_lane.Handler) as server:
    server.key_file = scratch / "forge.key"
    server.serve_forever()
PY_RELAY
run "$nexus" python3 -m http.server 8080 --bind 10.77.241.3 --directory "$scratch/nexus/state" >/dev/null 2>&1 &
run "$nexus" python3 -m http.server 9080 --bind 10.77.241.3 --directory "$scratch/nexus/state" >/dev/null 2>&1 &
inference() { run "$lynx" curl -fsS --noproxy '*' --max-time 2 http://10.77.241.3:8080/ >/dev/null 2>&1; }
expect_inference() {
    local deadline=$((SECONDS + ${1:-30}))
    while ((SECONDS < deadline)); do
        if inference; then return; fi
        sleep 1
    done
    echo "expected inference transport" >&2
    exit 1
}
expect_inference
expect_failure run "$lynx" curl -fsS --noproxy '*' --max-time 1 http://10.77.241.3:9080/ >/dev/null 2>&1
run "$lynx" python3 - "$src" "$scratch" <<'PY'
import json
from pathlib import Path
import sys
import time
import urllib.error
import urllib.request

src, scratch = map(Path, sys.argv[1:])
sys.path.insert(0, str(src))
sys.path.insert(0, str(src.parents[1] / "autonomy/agent"))
import forge_lane
import forge_pull
from jobqueue import JobQueue

msg = forge_lane.forge.log_message("Aria", "Lynx", None, None, "held", "test", "Aria: whole message")
unrelated = forge_lane.forge.log_message("Aria", "Iris", None, None, "held", "test", "Aria: private to Iris")
key = (scratch / "forge.key").read_text().strip()
url = forge_pull.ADDRESS + "/v1/inbox"
try:
    urllib.request.urlopen(url, timeout=2)
except urllib.error.HTTPError as error:
    assert error.code == 403
else:
    raise AssertionError("unauthenticated inbox was visible")
queue = JobQueue(scratch / "jobs")
base = scratch / "outbox"
forge_pull.pull(base, key, queue)
assert queue.claim_next()[1].endswith("whole message")
assert queue.claim_next() is None
assert json.loads((base / "presence.json").read_text())["me"] == "Lynx"
with forge_lane.forge.db() as conn:
    for row_id, status in [(msg, "delivered-later"), (unrelated, "held")]:
        assert conn.execute("SELECT status FROM messages WHERE id=?", (row_id,)).fetchone()[0] == status
base.joinpath("outbox").mkdir()
msg_id = "20261221T190000-deadbeef"
outgoing = base / "outbox" / (msg_id + ".json")
message = {"id": msg_id, "to": "Gwyn", "mode": "say", "message": "lab message", "created": time.time()}
for _ in range(2):
    outgoing.write_text(json.dumps(message))
    forge_pull.pull(base, key, queue)
    assert not outgoing.exists()
assert (scratch / "outbound").read_text().splitlines() == ["Lynx Gwyn lab message"]
blocked = [
    dict(message, to="Rose"),
    dict(message, message="[To Rose] letter"),
    dict(message, message="[My letters]"),
    dict(message, message="[My letters] through Chiron"),
    dict(message, message="  [mY LeTtErS] through Tom"),
]
for index, item in enumerate(blocked):
    item["id"] = f"20261221T190000-{index:08x}"
    pending = outgoing.with_name(item["id"] + ".json")
    pending.write_text(json.dumps(item))
    forge_pull.pull(base, key, queue)
    assert pending.is_file()
    pending.unlink()
assert (scratch / "outbound").read_text().splitlines() == ["Lynx Gwyn lab message"]
(scratch / "forge.key").unlink()
try:
    forge_pull.pull(base, key, queue)
except urllib.error.HTTPError as error:
    assert error.code == 403
else:
    raise AssertionError("revoked credential still worked")
PY

before=$(run "$chiron" wg show lark-carrier endpoints)
run "$stranger" python3 -c 'import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.sendto(b"unrelated",("198.18.6.1",51821))'
[[ $before == "$(run "$chiron" wg show lark-carrier endpoints)" ]]
expect_inference
door "$lynx" lynx shutdown
door "$lynx" lynx boot
expect_inference
door "$lynx" lynx off
door "$lynx" lynx boot
expect_failure inference
expect_failure ip -n "$lynx" link show lark-inner 2>/dev/null
door "$lynx" lynx on
expect_inference
ip -n "$chiron" link set bridge down
expect_failure inference
ip -n "$chiron" link set bridge up
expect_inference
relay_config=/etc/wireguard/chiron/lark-carrier.conf
run "$chiron" wg-quick down "$relay_config"
expect_failure inference
run "$chiron" wg-quick up "$relay_config"
relay_up=$SECONDS
expect_inference 60
echo "Full relay reset recovered in $((SECONDS - relay_up)) s with traffic"
run "$nexus" wg set lark-inner peer "$(cat "$scratch/lynx-inner.pub")" remove
expect_failure inference
door "$lynx" lynx off
door "$nexus" nexus off
if ip -n "$lynx" route show | grep -q '10\.77\.'; then exit 1; fi
if ip -n "$nexus" route show | grep -q '10\.77\.'; then exit 1; fi
echo "PASS: authenticated Forge pull and ACK, credential revocation, letter command rejection, inference route, blocked port, stranger packet, boot opt-in, switch-off, relay loss, WireGuard revocation and cleanup"
