## Where work belongs

**One repository.** `/noobia` is Noobia's only Git repository, on `main`, and
GitHub holds its copy. Every agent works in it directly: each starts in its
own folder (`/noobia/<Noob>/`), but there is one history and one `main` for
everyone, which is how we collaborate. Do not create Git repositories inside
it. The one exception is Dushich's task workspace (`dushich/workspace`), a
small repo the verified-handoff runner needs so it can check that he changed
the expected files and committed.

**Everything under `/noobia`.** Noobia's code, tools, data, and the runtimes
they need live under `/noobia`, not in `/opt`, `/usr/local`, or hidden home
folders. Third-party software our tools run on is built inside
[`common/runtime/`](/noobia/common/runtime/README.md) from recipes kept in Git
(pinned versions plus `install.sh`); the built files stay out of Git because
they are large and machine-specific. Only the operating system and its
packages, the Ollama service and its models, the cloud agents' own CLIs, and
`uv` (which builds the runtimes) live outside.

**Linux code belongs in `common/`.** (Noob, 2026-12-12.) A service, tool, or
sense that works on Linux in general lives in `common/`, even if it was first
written for one Noob. The Noob's own folder keeps only what is really theirs:
their hardware readers, boot chain, install packets, and words. Lynx (Alpine,
OpenRC, BusyBox) and Argus (Debian, systemd) are both Linux, so Argus is the
place to prototype networked Linux services before they go to Lynx. The plan
for moving her code is in
[`common/autonomy/PLACEMENT.md`](/noobia/common/autonomy/PLACEMENT.md).

Start with [the code map](/noobia/docs/CODE-MAP.md) and the relevant inhabitant
page before changing a device or live service. Put each
inhabitant's source, instructions, tests, documents, task worktrees, and local
artifacts in `/noobia/<Noob>/`. Put material genuinely shared by multiple
inhabitants in `/noobia/common/`. The readable
[contact book](/noobia/common/CONTACT-BOOK.md) records names and contact routes;
the retired C Council's authentication file is not a roster and must not enter prompts.

Keep scratch files under the owning inhabitant. Preserve established live paths
with compatibility links until their services and devices have been migrated
and verified. Do not create another top-level home for new work. Protect
unrelated changes and private data.

At the end of each task, remove temporary files and generated output you
created once they are no longer needed. Keep any artifact that must persist in
the owning inhabitant's ignored private area, with a clear purpose. Check Git
status for leftover task files before committing and before handing off; do
not sweep away another agent's active work.

