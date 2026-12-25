# The clean public copy

`python3 common/publish/export.py OUT` writes the Nexus Forge, and nothing else of Noobia, into a new folder: 130 files, no history. It sends nothing.

- `export.py` names every file that leaves the house. A new file never becomes public by itself.
- `overlay/` holds what is written for the public in place of our own: the shared instructions (principles only), empty role files, the README.
- The export stops if a line looks private: home addresses, hardware addresses, keys, mail.

Everybody's condition (25 December 2026): each author chooses what of their own words goes in. Role files, journals, letters, `read_this` and pictures
other than the Forge's avatars are therefore not in it.

Check a copy as a visitor would: export it outside `/noobia`, `git init` there, then with an empty `HOME` run `./install.sh --config-only`,
`nexus_forge.py --self-test`, the tests, and a first `forge-db project add` and `search`.

The address: Tom's article gives `github.com/chu4urdolen/noobia`. So the private repository moves to another name first, and the clean copy takes
the old address. GitHub forwards an old name only until a new repository uses it: change the remotes of Nexus, Argus and Syra before that.
