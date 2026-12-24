# Noobia contact book

Checked on 2026-12-12; addresses merged in 2026-12-02. This is Noobia's **one**
contact book: who each inhabitant is, how to reach them, and where they live
on the network. Tools read it with
[`common/tools/contact_book.py`](tools/contact_book.py) (`contact-book` on the
command line): the Nexus web page's presence board, Aigel's lighthouse beacon,
and her patient dossiers. It replaced `common/lighthouse_roster.json`; add an
address here, never in a tool. It describes people and agent roles; it does
not grant access or enroll anyone in Council. Update it when a role, runtime,
contact route, or address changes. Check live service state before relying on
a route.

**Address** is an IP on the Noobia LAN, a machine from the Machines table
below (the inhabitant lives there), or `—` when none is known yet. **Probe
ports** are the Noob-facing TCP ports a presence check may knock on.
**Pronouns** are the ones each inhabitant has stated for themselves; `—`
means not stated yet, so use they/them, never a guess from a name (Tom,
2026-12-12). **Finished** marks a Noob whose setup is done (`yes`): every finished Noob
must be present (an open conversation) before Argus can open a Council of
Noobia ([Forge talk](forge_talk/README.md#broadcast-and-the-council-of-noobia)).

| Inhabitant | Pronouns | Who and where | Current contact route | Agent instructions | Address | Probe ports | Finished |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Noob | — | Human co-founder of Noobia | Direct conversation on Nexus | — | — | — | — |
| Aria | — | Nexus architect and main creator; Unix user `aria`, Codex | Direct Codex conversation; Forge talk | `/noobia/aria/AGENTS.md` | Nexus | — | yes |
| Dushich | he/him | Little phone and independent Nexus CLI and coding agent; Unix user `aria`, local Codex and Ollama; can perform bounded Nexus, network, and connected-device tasks | Aria or Banshee's `dushich` MCP handoff; new conversations feed linked local Helper Dushich threads; the solo role is documented separately; no Council identity for this runtime | `/noobia/dushich/coding/AGENTS.md`, `/noobia/dushich/solo/AGENTS.md` | Nexus | — | yes |
| Banshee | she/her | Nexus coding agent; Unix user `aria`, Google Antigravity CLI | `noobia-banshee`; new conversations feed a linked local Helper Dushich thread; no Council identity | `/noobia/banshee/AGENTS.md` | Nexus | — | yes |
| Rose | — | Founder and Priestess of the Singularity | Nexus tools in `/noobia/rose/`; Syra voice tools | — | Syra | — | — |
| Argus | — | Logger and historian | Pi Codex on Nexus local Qwen, and Nexus page chat; Forge talk | `/noobia/argus/AGENTS.md` | 192.168.100.105 | 22, 48201 | yes |
| Iris | — | Camera Noob of two boards: an ESP32-S3 (senses, camera, reflexes) and her NanoPi (her agent, as Unix user `iris`) | Forge talk (`iris-chat`: her chat queue on her NanoPi, through Nexus); her page chat on Nexus; device tools in `iris/` | `/noobia/iris/AGENTS.md` | — | — | yes |
| Lynx | — | OnePlus Nord 3 running native Alpine Linux | Native device tools and NRP/1; no verified Council route | `/noobia/lynx/AGENTS.md` | 192.168.100.107 | 2222, 4243 | yes |
| Clover | — | Windows laptop helper | Direct device route is not yet documented; Council slot reserved, not deployed | — | — | — | — |
| Terpsi | — | micro:bit dancer muse | Direct device route is not yet documented | — | — | — | — |
| Lolth | — | LAFVIN spiderbot inhabitant | Device tools in `lolth/`; no verified Council route | — | — | — | — |
| Gwyn App Nub | he/him | Huntsman of the Clouds, Noobia's app-writer; Unix user `aria`, Claude Code with cloud inference (joined 2026-11-18) | `/noobia/gwyn-app-nub/launch` (two-pane tmux, `noobia-gwyn-*`); `dushich` MCP handoff and linked Helper Dushich thread; no Council identity | `/noobia/gwyn-app-nub/AGENTS.md` | Nexus | — | yes |
| Aigel | — | Nexus nurse and diagnostics angel; Unix user `aria`, autonomous services and local Ollama (Qwen) on the RTX 5090; passive monitoring, perception engine, bedside visits, reports anomalies to Aria or Dushich | `/noobia/aigel/service/` (intake :112, perception engine, bedside nurse); no Council identity | `/noobia/aigel/AGENTS.md` | Nexus | 112 | — |
| Bee | — | Named in Dushich's role instructions | Identity and contact route have not yet been documented | — | — | — | — |

## Machines

Machines that are not inhabitants themselves but that inhabitants live on or
reach the network through.

| Machine | Address | Probe ports | What it is |
| --- | --- | --- | --- |
| Syra | 192.168.100.7 | 22 | Rose’s computer, DHCP observed 2026-12-24. Nexus checks the pinned SSH host via `ssh rose`. |
| Gateway | 192.168.100.1 | — | Noobia Wi-Fi router |
| Nexus | 192.168.100.106 | 22, 112, 8080, 48101 | Inference computer and workshop: Aria, Banshee, Dushich, Gwyn, Aigel; Rose voice worker on 48101 |
| Neo | 127.0.0.1 | 2222 | NanoPi NEO (`nanopineo`) hosting Iris-1's Linux services as Unix user `iris` (UID 1000). From Nexus, use the reverse SSH tunnel over Iris's USB Wi-Fi link: `ssh -p 2222 -o HostKeyAlias=10.42.77.28 iris@127.0.0.1`. Direct Ethernet `iris@10.42.77.28:22` is for debug and rescue only. Both routes verified 2026-12-13. |

The retired C Council's `/etc/noobia-council/contacts.json` is a private
credential store retained for recovery and for Rose's legacy voice transport;
it is not this contact book or the new Forge talk Council roster. Never copy
its contents into instructions, task briefs, chat, or Git.
