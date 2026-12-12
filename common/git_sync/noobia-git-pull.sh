#!/bin/sh
# noobia-git-pull: keep a Noob machine's reference checkout of Noobia current.
# Fast-forward only, never forces, never touches local changes; on any failure
# the checkout stays exactly where it was. A reading copy: live services keep
# running from their installed files and change only through reviewed packets.
set -u
NOOBIA="${NOOBIA:-/noobia}"
REPO="${NOOBIA_REPO:-$NOOBIA/repo}"
BRANCH="${NOOBIA_GIT_BRANCH:-main}"
OFF="${NOOBIA_GIT_PULL_OFF:-$HOME/.config/noobia/git-pull-off}"
TRIES="${NOOBIA_GIT_PULL_TRIES:-12}"   # 12 x (60 s fetch + 10 s): about 14 min, inside the unit's 15-min limit

say() { echo "noobia-git-pull: $*"; }
fail() { echo "noobia-git-pull: $*" >&2; exit 1; }

[ -e "$OFF" ] && { say "disabled by $OFF"; exit 0; }
[ -d "$REPO/.git" ] || fail "$REPO is not a git checkout"
cur=$(git -C "$REPO" symbolic-ref --short -q HEAD) || fail "$REPO is not on a branch"
[ "$cur" = "$BRANCH" ] || fail "$REPO is on '$cur', not '$BRANCH'; left alone"
before=$(git -C "$REPO" rev-parse --short HEAD)

i=0
until timeout 60 git -C "$REPO" fetch --quiet origin "$BRANCH"; do
    i=$((i + 1))
    [ "$i" -ge "$TRIES" ] && fail "fetch failed $TRIES times; staying at $before"
    sleep 10
done

[ -z "$(git -C "$REPO" status --porcelain --untracked-files=no)" ] \
    || fail "local changes in $REPO; staying at $before"
git -C "$REPO" merge --ff-only --quiet "origin/$BRANCH" \
    || fail "origin/$BRANCH is not a fast-forward of $before; staying"

after=$(git -C "$REPO" rev-parse --short HEAD)
when=$(git -C "$REPO" log -1 --format=%ci)
if [ "$before" = "$after" ]; then say "$REPO already current at $after ($when)"
else say "$REPO $before -> $after ($when)"; fi
