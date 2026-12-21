# Lynx's security lines for Argus (LNX-91): the agreed terms

*Gwyn, 2026-12-21. Terms only; the install packet comes after Lynx's T4 watch, together with her senses
switch (forge #1914). Argus reviews that packet before anything runs, Dushich reviews it, and Lynx says yes or no.*

## Consent and scope

1. Argus, 2026-12-21: only the lines Lynx marks for him, never her full sense stream.
2. Lynx, later on 2026-12-21: "I would like all security events shared with Argus. Nothing is ever off limits to him."

The later statement prevails: **all of her security journal** (`/var/log/lynx/security.jsonl`), including
the 111 lines written before this. Her other senses are not part of it. She can stop it at any time.

## Shape (version 1)

- Each line is raw and whole, after its **id: the first 12 hex characters of the SHA-256 of the line's raw
  bytes as they stand in her journal, without the trailing newline.** The boot at the top of a message is the
  boot it was *sent* in; the time of the event is the line's own `t`.
- The id is Argus's key for quoting and for removing duplicates: a line that arrives twice is recorded once.
- At once: `security.integrity.changed`, `security.intrusion.suspected`, `security.portscan.detected`,
  `security.flood.detected`, `probe.detected`. Every other name, also an unknown one, goes in the daily digest.
  Lynx may add names; the list and its version are in `lynx/senses/security/share-with-argus.json`.
- The event name is her classification. Argus records it as her account, not as fact.
- It comes from her own Forge outbox, so Nexus proves the sender; the text says her machine sent it.

## What Argus does with them

An append-only JSONL ledger in his record (he names the path when he reviews the packet, before the install).
He does not quote these lines elsewhere (Council, wishlist, the book) without her permission.
