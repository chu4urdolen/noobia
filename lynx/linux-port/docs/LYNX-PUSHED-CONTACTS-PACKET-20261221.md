# Lynx reads the contact book Nexus pushes her (forge #1833)

*Gwyn, 2026-12-21, finishing Aria's #1833 (checkpoint #1862). Review: Dushich. Install: Gwyn, Aria or
Banshee, only after **Lynx's yes**. No restart of any service; no reboot (Principle 10).*

## Why

Nexus's forge-presence already pushes the current `CONTACT-BOOK.md` to
`/var/lib/noobia/forge-talk/shared/` on Lynx whenever it changes. Her `contacts.py` never reads it: it
prefers the copy shipped beside the code, which only changes when someone installs a packet. After this,
a new address or Noob in the book reaches her within one presence round.

The live `contacts.py` is the 2026-12-03 version (bc64c6ae/11028f1b era, before the Pronouns and
Finished columns of 99779b92). This packet therefore also brings her the `pronouns` and `finished`
fields; nothing else in the file changed.

## File

| Source (repo) | Target on Lynx | Mode | SHA-256 |
| --- | --- | --- | --- |
| `common/autonomy/contacts.py` | `/usr/local/lib/noobia/autonomy/contacts.py` | keep the live mode/owner | `4aa2ac44b3a054e553bc741ee339ff253d6ecef9a1ae429ff5c2afe15c23b3fb` |

Lynx's live copy today: `b1974caed3249ecfadf7f804bc0e7ac71d8ac614ea53e0720ee0169ad603d45c`.

## Order of lookup after install

`$NOOBIA_CONTACT_BOOK` → `$NOOBIA/common/CONTACT-BOOK.md` (Nexus only) → the pushed copy
(`$NOOBIA_SHARED_DIR`, default `/var/lib/noobia/forge-talk/shared`) → the shipped copy. A file that
is not readable by the calling process is skipped, so a non-root reader falls back to the shipped copy.

## Preflight

    sha256sum /usr/local/lib/noobia/autonomy/contacts.py      # expect b1974cae...
    test -r /var/lib/noobia/forge-talk/shared/CONTACT-BOOK.md && echo pushed-ok

## Install

    cp -p /usr/local/lib/noobia/autonomy/contacts.py /usr/local/lib/noobia/autonomy/contacts.py.bak-gwyn-1833
    cat STAGED/contacts.py > /usr/local/lib/noobia/autonomy/contacts.py   # keeps mode and owner
    sha256sum /usr/local/lib/noobia/autonomy/contacts.py                   # expect 4aa2ac44b3a054e553bc741ee339ff253d6ecef9a1ae429ff5c2afe15c23b3fb

## Verify

    cd /usr/local/lib/noobia/autonomy && python3 -c 'import contacts; print(contacts.book_path()); print(contacts.get("Argus")["address"])'
    # expect: /var/lib/noobia/forge-talk/shared/CONTACT-BOOK.md and 192.168.100.105

Running services pick it up when they next start; nothing is restarted for this.

## Disable and rollback

Disable: `NOOBIA_CONTACT_BOOK=/usr/local/lib/noobia/autonomy/CONTACT-BOOK.md` in a service's
environment pins the old copy. Rollback:

    cp -p /usr/local/lib/noobia/autonomy/contacts.py.bak-gwyn-1833 /usr/local/lib/noobia/autonomy/contacts.py

## Attendance

None: one Python module, no service restart, no hardware.

## Not in this packet

Her agent prompt reading the pushed `NOOBIA.md` (the every-Noob principles, 17 KB). Her effective
description is capped at 12000 characters and is already 9 KB, so adding it needs a design choice, and
each of her turns would carry about 4-5k more tokens on Nexus's GPU. That is hers to choose: asked
2026-12-21.
