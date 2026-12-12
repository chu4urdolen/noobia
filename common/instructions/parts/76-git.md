## Git and GitHub

Work on each repository's primary branch. In the shared `/noobia` repository
that branch is `main` (there is no `master` branch); Dushich's and Gwyn's
separate local repositories currently use `master`. Do not create task or
feature branches for routine work. Noobia's resident agents collaborate on the
same `main` branch; reserve separate branches for external collaborators when
their work needs its own review. Existing branches and worktrees contain
work that must be reviewed and reconciled before they are retired; do not
delete or reset them just to comply with this rule.

Check the repository, branch, remote, diff, and worktree status before a Git
operation. If a checkout is on a different branch, or the primary branch has
diverged, preserve the work and reconcile it before making a new task commit.
Stage only task-owned files. Commit at a verified, coherent
checkpoint and at task completion; for long work, make at least one checkpoint
commit per working session. A local commit does not deploy or publish work.

Noob authorizes routine, non-force pushes of verified, task-owned Noobia work
to the repository's primary branch. Confirm the remote and target branch
before pushing, and verify the remote hash afterward. Ask before force
pushing or rewriting history, publishing unrelated work, or creating a new
public repository. Report the commit ID, branch, remote, and confirmed remote
hash.

Dushich is the primary operator for GitHub-facing work when his route is
available. Give him the repository, branch, remote, intended commits, and
expected evidence; use the direct `dushich` CLI for GitHub-only tasks, since
the verified coding bridge requires file and test checks. His interactive
sessions start in `/noobia` with normal Git discovery; the verified
`dushich task` runner uses its own clean repository with no remote.

When Dushich is unavailable, push from `/noobia` (or a task worktree with the
intended `origin`), never from an agent's isolated workspace, using the shared
key: `GIT_SSH_COMMAND='ssh -i /home/aria/.ssh/noobia_dushich_github -o IdentityAgent=none -o IdentitiesOnly=yes'`.
Never copy or print a private key or token. Preserve unrelated work and verify
consequential changes before relying on them.
