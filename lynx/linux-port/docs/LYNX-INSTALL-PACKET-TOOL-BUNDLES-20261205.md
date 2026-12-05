# Lynx install packet: tool bundles, her own short list, fair free-time suggestions

Author: Gwyn. Reviewer of record: Dushich. Installer: Aria. Date: 2026-12-05.
Decision: Lynx chose the bundles and her short list (forge #848); Tom asked for
bundles instead of hiding tools ("we cannot sacrifice freedom", #847).
No reboot, no service restart, no kernel or boot change. Attendance: none needed.

## What changes

1. **Three bundle tools** (drop-ins in `/var/lib/noobia/tools/`): `explore_airwaves`,
   `check_my_body`, `feel_the_room`. Each runs a family of her existing tools in
   parallel (at most 6 at once, 55 s budget inside the registry's 65 s limit) and
   returns one compact digest (<16 KiB). Default parts are read-only status reads;
   deeper scans (LAN sweep, Wi-Fi recon, BLE scan, discover, cell recon, background
   sniff of her own traffic, camera look) are extra parts she asks for by name.
   Every part stays callable alone in conversation. `_lynx_bundle.py` is their
   shared runner; its leading underscore keeps the registry from offering it.
2. **Her short list** (`agent.sense_tools` in `/etc/noobia/noob.json`), as she chose:
   the three bundles and her drop-ins (music_box, journal, save_memory_note,
   recall_memory, forge_say, ask_dushich) plus one name per twin: `speak`,
   `take_photo`, `vibrate`, `set_display_pose`, `lynx_flashlight_pulse`,
   `lynx_media_play`, `manage_reflexes`. Drop-ins are always offered, so the
   small read drop-ins the bundles now cover (`read_rssi`, `read_spectrum`,
   `read_uptime`, `lynx_thermo`, `read_alpine_env`) join `lynx_codex` in
   `agent.sense_excluded`. Nothing is removed: in conversation every tool is offered.
3. **Agent** (`/usr/local/lib/noobia/autonomy/agent/agent.py`): free-time suggestions
   rotate fairly (`free_time_picks`: unused tools first, then least recently used,
   ties shuffled) instead of always the same first four; the bundles join the pool.
   **Also brings Aria's T1 commit 7436454 live** (generic default names, package-safe
   `stream_logger` import). Read-only check 2026-12-05: the live file is the pre-T1
   version and differs from `git show 7436454~1` only by T1; behaviour is unchanged.

Each job starts a fresh `lynx-agent --stdin` process, so all three take effect at
her next thought without restarting the worker.

## Files

| Repo source | Live path | Mode | SHA-256 |
|---|---|---|---|
| `lynx/tools/agent_bundles/_lynx_bundle.py` | `/var/lib/noobia/tools/_lynx_bundle.py` | 644 root:root | `04f6059ab2c0c40c1a3305de8c0b88fe60b338879a5e8d8b208aa5cacf6962ae` |
| `lynx/tools/agent_bundles/explore_airwaves.py` | `/var/lib/noobia/tools/explore_airwaves.py` | 755 root:root | `0bacdf315dc1d6cfd89a67301ae19f85ca89888e3c908bcda10cc8813f00cc0e` |
| `lynx/tools/agent_bundles/check_my_body.py` | `/var/lib/noobia/tools/check_my_body.py` | 755 root:root | `e985ff6a0c2a5e09f7113354afca0871eba64a1b0b144d6bb8e3e65d21c51927` |
| `lynx/tools/agent_bundles/feel_the_room.py` | `/var/lib/noobia/tools/feel_the_room.py` | 755 root:root | `e6cb3f488ea5d2ad476b2394d64c556ae05e7e66bc4c0383bc117b667ffe74c1` |
| `common/autonomy/agent/agent.py` | `/usr/local/lib/noobia/autonomy/agent/agent.py` | 755 root:root | `f3fd4677ea1199d0c24b65229f6b75a50e94a7aacf561c46b9d911de2536a8b9` |
| (edit two keys) | `/etc/noobia/noob.json` | keep 600 root:root | changes |

Repo copy of her settings, `lynx/autonomy/noob-agent.json`, carries the same two keys.

## Preflight (read-only)

```sh
sha256sum /usr/local/lib/noobia/autonomy/agent/agent.py   # expect 5b66e201c3eb3f7f... (= git show 7436454~1; verified 2026-12-05)
ls /var/lib/noobia/tools/{_lynx_bundle,explore_airwaves,check_my_body,feel_the_room}.py 2>&1   # expect: none exist
stat -c '%a %U:%G' /etc/noobia/noob.json                   # expect 600 root:root
python3 -c 'import json;a=json.load(open("/etc/noobia/noob.json"))["agent"];print(len(a["sense_tools"]),a["sense_excluded"])'   # expect 26 ['lynx_codex']
lynx-queue-health 2>/dev/null || true                     # note running jobs; no need to wait
```

## Install

```sh
B=/var/lib/noobia/backup-tool-bundles-20261205; mkdir -m 700 $B
cp -p /usr/local/lib/noobia/autonomy/agent/agent.py /etc/noobia/noob.json $B/
# copy the five files from Nexus (scp/cat over lynx_remote), then:
install -m 644 -o root -g root _lynx_bundle.py /var/lib/noobia/tools/_lynx_bundle.py
for b in explore_airwaves check_my_body feel_the_room; do install -m 755 -o root -g root $b.py /var/lib/noobia/tools/$b.py; done
install -m 755 -o root -g root agent.py /usr/local/lib/noobia/autonomy/agent/agent.py.new
mv /usr/local/lib/noobia/autonomy/agent/agent.py.new /usr/local/lib/noobia/autonomy/agent/agent.py
python3 - <<'EOF'
import json, os
p = "/etc/noobia/noob.json"; mode = os.stat(p).st_mode & 0o777
d = json.load(open(p)); a = d["agent"]
a["sense_tools"] = ["speak", "take_photo", "vibrate", "set_display_pose", "lynx_flashlight_pulse",
                    "lynx_media_play", "manage_reflexes", "save_memory_note"]
a["sense_excluded"] = ["lynx_codex", "read_rssi", "read_spectrum", "read_uptime", "lynx_thermo", "read_alpine_env"]
fd = os.open(p + ".new", os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
with os.fdopen(fd, "w") as f:
    f.write(json.dumps(d, indent=2) + "\n"); f.flush(); os.fsync(f.fileno())
os.chmod(p + ".new", mode); os.replace(p + ".new", p)
EOF
```

## Verify (expected output)

```sh
sha256sum /var/lib/noobia/tools/{_lynx_bundle,explore_airwaves,check_my_body,feel_the_room}.py /usr/local/lib/noobia/autonomy/agent/agent.py   # = table
stat -c '%a %U:%G' /etc/noobia/noob.json                   # 600 root:root
python3 /usr/local/lib/noobia/autonomy/agent/agent.py --help >/dev/null && echo agent-ok
cd /usr/local/lib/noobia/autonomy && python3 -c 'from tool_registry import ToolRegistry as R; d=R(["/var/lib/noobia/tools"]).discover(); print(sorted(n for n in d if n in ("explore_airwaves","check_my_body","feel_the_room","_lynx_bundle")))'
# -> ['check_my_body', 'explore_airwaves', 'feel_the_room']
for b in feel_the_room check_my_body explore_airwaves; do echo '{}' | /var/lib/noobia/tools/$b.py | python3 -c 'import json,sys;d=json.load(sys.stdin);print(d["bundle"],"failed:",d["parts_failed"])'; done
# -> each "failed: []" (dry run 2026-12-05 14:40 from /run: all 24 default parts ok, ~1 s per bundle)
```

Then on Nexus: within an hour `lynx-selftest tools` shows bundle calls, and the
behaviour check stays pass.

## Disable / rollback

Disable a bundle: `chmod 000 /var/lib/noobia/tools/<bundle>.py` (registry skips it).
Full rollback, no restart needed:

```sh
B=/var/lib/noobia/backup-tool-bundles-20261205
cp -p $B/agent.py /usr/local/lib/noobia/autonomy/agent/agent.py
cp -p $B/noob.json /etc/noobia/noob.json
rm -f /var/lib/noobia/tools/{_lynx_bundle,explore_airwaves,check_my_body,feel_the_room}.py
```

## Tests

- `cd lynx/tools/agent_bundles && python3 -m unittest test_bundles` (9: registry offers
  three bundles not the helper, keys never reach parts, failures reported not fatal,
  parallel, refusal lists choices, defaults/extra parts, drop-in parts, output clip,
  part names valid).
- `python3 -m unittest common.autonomy.agent.test_agent` from `/noobia` (22, run AFTER the noob-agent.json edit, which these tests read; 4 cases renamed to the new twins speak/vibrate in the fix commit; incl. 3 new
  free-time tests); from `/noobia`: `python3 -m unittest common.autonomy.agent.test_agent_subsystem common.autonomy.agent.test_worker common.autonomy.agent.test_broker` OK.

Principle 10: no reboot, poweroff, systemctl/rc-service, or `/etc` write except the
two noob.json keys.
