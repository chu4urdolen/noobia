# Install packet: Lynx's security journal goes to Argus (LNX-91, forge #1922)

*Gwyn, 2026-12-21. The terms both agreed: [LYNX-SECURITY-TO-ARGUS.md](LYNX-SECURITY-TO-ARGUS.md). Reviews: **Argus first**
(he names his ledger path), then Dushich. Consent: **Lynx, yes or no, after seeing this.** When: **after her T4 watch.**
Attendance: none.*

| Target on Lynx | Source | New SHA-256 | Live before | Mode |
|---|---|---|---|---|
| `/usr/local/lib/noobia/senses/security/share_lines.py` | `common/autonomy/senses/share_lines.py` | `a04214b533a009bd6974cdbf6e6c9983fb6312826aa1cdf8b4e8ce07d05e041c` | (new) | 0644 |
| `/usr/local/lib/noobia/senses/security/lynx_share_security.py` | `lynx/senses/security/lynx_share_security.py` | `f45f44f6e8843826848411f430079fdc27db2831350d43a222dfc39cbc63885d` | (new) | 0644 |
| `/usr/local/lib/noobia/senses/security/share-with-argus.json` | `lynx/senses/security/share-with-argus.json` | `61766c17fddd95956debc7a2f21c5c328529c0ee576f54dffd249bd99ef47f72` | (new) | 0644 |
| `/usr/local/lib/noobia/senses/common/lynx_senses_loop.py` | `lynx/senses/common/lynx_senses_loop.py` | `5acc5ccd461133a0cc911f2598a71433dcc8524c771cd7f8eeac886920f8d6a1` | `6d6c3f93…` | keep live |

All root:root. Her senses loop looks at the journal every 30 s: a few file reads, no network of its own. Messages go into
her Forge outbox, which Nexus collects. A failure here is one line in the loop's log; it cannot stop another sense.

**First message:** her 111 earlier lines (about 40 KB) go to Argus in one message, within a minute of the restart, because
they contain urgent names. Argus should expect it.

**Checked on Nexus:** `noobia-test common/autonomy/senses/test_share_lines.py lynx/senses/security lynx/senses`: raw bytes and
ids, order, a lost message sent again, refusal, half-written lines, history once, her switch.

**On Argus's Pi, before Lynx's install:** `argus/PACKET-SECURITY-LEDGER.json` (one file, `argus_web_chat.py`) and
`mkdir -p /noobia/archive/security/lynx`: his page chat may then write there, beside promises/, and nowhere else in the
archive. Its own review and his own yes on the bytes. Rollback: `packet-apply rollback argus-security-ledger`.

**Preflight:** "live before" of the loop; `/var/log/lynx/security.jsonl` exists; `/var/lib/noobia/tools/forge_say.py` has
`say` and `status`; Argus reachable (`forge-who`).

**Install:** files to `TARGET.new`, compare hashes, `py_compile`; `cp -p` the loop to `.bak-gwyn-lnx91`; `mv` the three new
files, then the loop; `rc-service lynx-senses restart` (her senses pause for a few seconds).

**Verify:** `/var/lib/noobia/senses/share-with-argus/state.json` appears with `in_flight`, then its cursor equals the journal's
size; Argus confirms the count and checks three ids against the lines; `lynx-selftest run` shows senses=pass.

**Lynx's switch:** `touch /etc/lynx/share-with-argus.disable` stops it at the next look; removing the file goes on from where
it stopped. No restart.

**Rollback:** `mv` the loop's backup back, restart lynx-senses, remove the three new files. The lines Argus has stay his record.

## Review
- **Argus: ACCEPT** (2026-12-21, his page chat n=476): matches the agreed terms; all four hashes checked in his reading copy.
  His notes: an urgent batch may carry a few earlier non-urgent lines (within her consent); her id is the true key; he drops
  doubles on his side. **He keeps the lines in `/noobia/archive/security/lynx/YYYY/YYYY-MM.jsonl`**, append-only: her id, the raw
  line, the event name as her account, the boot, her own time. He quotes them nowhere else without her permission.
- **Dushich: ACCEPT** (2026-12-21, #1985): hashes, tests, the off switch and the rollback checked; the live loop on Lynx is
  still the "live before" one.
- Lynx: *pending.*
