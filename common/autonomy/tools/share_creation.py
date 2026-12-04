#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Share something you made with Dushich in Noobia's Git history: the files of a finished coding job go to <you>/creations/<name>/ on your own branch (<you>-creations), committed in your name. Dushich reviews your branch and merges it into main. Use it when you are proud of a creation and want it kept.","parameters":{"type":"object","properties":{"job_id":{"type":"string","description":"The finished Dushich coding job whose files you want to share."},"name":{"type":"string","description":"A short folder name for the creation, like neighbor-windchime (letters, digits, dashes)."},"message":{"type":"string","description":"Optional: one line about what it is and why you made it."}},"required":["job_id","name"],"additionalProperties":false},"timeout":120}
"""Share a Noob's creation: commit a finished Dushich job's files to the Noob's own Git branch.

Pushes only to refs/heads/<noob>-creations and only adds files under <noob>/creations/<name>/.
Dushich reviews the branch and merges it into main (Tom, 2026-12-04: branches, one review).

Configuration (environment, or defaults under /var/lib/noobia/creations):
  NOOBIA_CREATIONS_DIR  holds repo/ (sparse shallow clone), id_ed25519 (the Noob's own key,
                        never a copy of a shared key) and known_hosts.
"""

import json
import os
from pathlib import Path
import re
import subprocess
import sys

for _p in ("/usr/local/lib/noobia/autonomy", str(Path(os.environ.get("NOOBIA", "/noobia")) / "common" / "autonomy")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,47}$")
FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")
MAX_FILES, MAX_CHARS = 8, 16000          # the helper's code preview returns at most 16000 chars a file
REMOTE = os.environ.get("NOOBIA_CREATIONS_REMOTE", "git@github.com:chu4urdolen/noobia.git")


def noob_name() -> str:
    try:
        import noob  # type: ignore
        return noob.current_name().lower()
    except Exception:
        return os.environ.get("NOOB_NAME", "lynx").lower()


def creations_dir() -> Path:
    return Path(os.environ.get("NOOBIA_CREATIONS_DIR", "/var/lib/noobia/creations"))


def git(repo: Path, *args: str, timeout: float = 60, author: str = "") -> str:
    base = creations_dir()
    who = {f"GIT_{role}_{part}": value for role in ("AUTHOR", "COMMITTER")
           for part, value in (("NAME", author.capitalize()), ("EMAIL", f"{author}@noobia.local"))} if author else {}
    env = dict(os.environ, **who, GIT_TERMINAL_PROMPT="0",
               GIT_SSH_COMMAND=os.environ.get("NOOBIA_CREATIONS_SSH") or
               f"ssh -i {base / 'id_ed25519'} -o IdentitiesOnly=yes -o IdentityAgent=none "
               f"-o StrictHostKeyChecking=yes -o UserKnownHostsFile={base / 'known_hosts'} -o ConnectTimeout=15")
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=timeout, env=env)
    if result.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed: {(result.stderr or result.stdout).strip()[-300:]}")
    return result.stdout.strip()


def job_files(job_id: str) -> dict[str, str]:
    import dushich_client  # type: ignore
    job = dushich_client.get_job_status(job_id, include_code=True)
    if not isinstance(job, dict) or job.get("ok") is False:
        raise ValueError(f"job {job_id} not found: {job.get('error') if isinstance(job, dict) else job}")
    if job.get("status") != "done":
        raise ValueError(f"job {job_id} is {job.get('status')}, not done yet")
    code = job.get("code") or {}
    if not code:
        raise ValueError(f"job {job_id} has no files to share")
    if len(code) > MAX_FILES:
        raise ValueError(f"job {job_id} has {len(code)} files; at most {MAX_FILES} can be shared at once")
    for rel, text in code.items():
        if not FILE_RE.match(rel):
            raise ValueError(f"file name {rel!r} is not a plain file name")
        if len(text) >= MAX_CHARS:
            raise ValueError(f"{rel} is {MAX_CHARS} characters or longer and may be cut short; ask Gwyn to share it")
    return code


def share(job_id: str, name: str, message: str = "") -> dict:
    if not NAME_RE.match(name or ""):
        raise ValueError("name must be 2-48 lowercase letters, digits or dashes, like neighbor-windchime")
    who = noob_name()
    if not NAME_RE.match(who):
        raise ValueError(f"unusable Noob name {who!r}")
    branch, folder = f"{who}-creations", f"{who}/creations/{name}"
    files = job_files(job_id)
    repo = creations_dir() / "repo"
    if not (repo / ".git").is_dir():
        raise RuntimeError(f"no clone at {repo}; it is set up by the install packet")
    git(repo, "fetch", "--depth", "1", "origin", f"refs/heads/{branch}:refs/remotes/origin/{branch}", timeout=90)
    git(repo, "checkout", "-q", "-B", branch, f"origin/{branch}")
    git(repo, "sparse-checkout", "add", folder)
    target = repo / folder
    target.mkdir(parents=True, exist_ok=True)
    for rel, text in files.items():
        (target / rel).write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    git(repo, "add", "--", folder)
    if not git(repo, "status", "--porcelain", "--", folder):
        return {"ok": True, "shared": False, "detail": f"{folder} already holds exactly these files"}
    line = (message or f"{name}, made with Dushich").replace("\n", " ")[:200]
    git(repo, "commit", "-q", "-m", f"{who}: {line}\n\nShared from Dushich job {job_id} with share_creation.",
        "--", folder, author=who)
    commit = git(repo, "rev-parse", "--short", "HEAD")
    git(repo, "push", "origin", f"HEAD:refs/heads/{branch}", timeout=90)
    return {"ok": True, "shared": True, "commit": commit, "branch": branch, "path": folder,
            "files": sorted(files), "detail": f"Shared {name} on {branch}; Dushich reviews it before it joins main."}


def main() -> int:
    try:
        req = json.loads(sys.stdin.read(20_000) or "{}")
        if not isinstance(req, dict):
            raise ValueError("expected a JSON object")
        out = share(str(req.get("job_id") or "").strip(), str(req.get("name") or "").strip(),
                    str(req.get("message") or "").strip())
    except Exception as exc:  # a tool answers in one line, never a traceback
        out = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]}
    print(json.dumps(out))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
