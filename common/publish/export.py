#!/usr/bin/env python3
"""The clean public copy of the Nexus Forge (all Noobs and Tom, 25 December 2026: the big repository becomes private, the invitation stays open).

    python3 common/publish/export.py OUT        OUT must not exist yet. Nothing is sent anywhere.

Only files named in FILES leave the house, as they are in the last commit; a new file never becomes public by itself. OVERLAY holds files written
for the public in place of our own (role files, the shared instructions). Words of a Noob, such as role files, journals and letters, go in only when their
author chose so. The export stops if anything in it looks private (PRIVATE). There is no history in it.
"""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
OVERLAY = Path(__file__).resolve().parent / 'overlay'
FILES = '''
install.sh LICENSE RELEASE_NOTES README.md
common/FORGE.md common/nexus_forge common/dushich common/quota
common/tools/forge-db common/tools/forge_db.py common/tools/test_forge_db.py common/tools/dushich_explore.py common/tools/test_dushich_explore.py
common/tools/install_nexus_forge.sh common/tools/update_agents.sh common/tools/noobia_test.py common/tools/test_noobia_test.py
common/runtime/.gitignore common/runtime/install.sh common/runtime/forge-requirements.txt common/runtime/codex
common/bin/nexus-forge common/bin/forge-db common/bin/dushich common/bin/dushich-explore common/bin/dushich-status common/bin/dushich-summarizer
common/bin/noobia-quota common/bin/noobia-test common/bin/noobia-codex common/bin/codex-noobia common/bin/noobia-banshee
aria/codex-with-dushich aria/codex-pane-session.py aria/dushich-bridge aria/delegate-dushich aria/talk-to-dushich
banshee/launch banshee/with-dushich banshee/dushich_bridge.py banshee/banshee_helper_mirror.py banshee/session_link.py banshee/.agents/hooks.json banshee/.gitignore
gwyn-app-nub/launch gwyn-app-nub/auth gwyn-app-nub/session_link.py gwyn-app-nub/.gitignore
dushich/.gitignore dushich/coding/.gitignore dushich/coding/Modelfile dushich/coding/config.toml dushich/coding/dushich-launcher dushich/coding/dushich-task.py
dushich/coding/dushich_summarizer.py dushich/coding/test_dushich_summarizer.py dushich/coding/compact_output.py dushich/coding/test_compact_output.py
dushich/coding/model.json dushich/coding/ollama-override.conf
dushich/solo/.gitignore dushich/solo/launch dushich/solo/codex-solo dushich/solo/compact.py dushich/solo/test_compact.py dushich/solo/config.toml
pics/Aria pics/Banshee pics/Dushich pics/Gwyn pics/Rose/Rose.png
'''.split()
# What is ours alone, written so that it fits any house.
CHANGE = [('noobia_dushich_github', 'noobia_github'), ('HOME=/home/aria USER=aria LOGNAME=aria', 'HOME="$HOME" USER="$(id -un)" LOGNAME="$(id -un)"'),
          ('192.168.100.1,', '192.0.2.1,')]
PRIVATE = re.compile(r'192\.168\.\d|\b10\.\d+\.\d+\.\d+\b|\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b|@gmail|dimitrov|todor|MTEL|M-Tel|1F6C|Sofia|noobia_dushich_github'
                     r'|BEGIN [A-Z ]*PRIVATE KEY|gsk_\w{20}|sk-[\w-]{20}|ghp_\w{20}|\btuya\b', re.I)
LINK = re.compile(r'\[([^\]]+)\]\(([^)#\s]+)(#[^)]*)?\)')


def git(*args):
    return subprocess.run(['git', '-C', str(ROOT), *args], check=True, capture_output=True, timeout=60).stdout


def text_of(path):
    try:
        return path.read_text(encoding='utf-8')
    except UnicodeDecodeError:
        return None


def unlink_missing(out, path, text):
    """A link to something that stays at home becomes its plain words."""
    def fix(match):
        target = match[2]
        if re.match(r'[a-z]+:', target):
            return match[0]
        place = out / target.removeprefix('/noobia/') if target.startswith('/noobia/') else path.parent / target
        return match[0] if place.exists() else match[1]
    return LINK.sub(fix, text)


def export(out):
    out.mkdir(parents=True)
    listed = git('ls-files', '-z', '--', *FILES).decode().split('\0')[:-1]
    for name in FILES:
        if not any(f == name or f.startswith(name + '/') for f in listed):
            raise SystemExit(f'STOP: {name} is not in Git')
    archive = subprocess.Popen(['git', '-C', str(ROOT), 'archive', 'HEAD', '--', *FILES], stdout=subprocess.PIPE)
    subprocess.run(['tar', 'xf', '-', '-C', str(out)], stdin=archive.stdout, check=True, timeout=60)
    if archive.wait(30):
        raise SystemExit('STOP: git archive failed')
    shutil.copytree(OVERLAY, out, dirs_exist_ok=True)
    found = []
    for path in sorted(p for p in out.rglob('*') if p.is_symlink() or p.is_file()):
        name = path.relative_to(out)
        if path.is_symlink():
            if os.path.isabs(os.readlink(path)) or not path.exists():
                found.append(f'{name}: the link leads to {os.readlink(path)}, which is not in the copy')
            continue
        text = text_of(path)
        if text is None:
            continue
        new = text
        for ours, everybodys in CHANGE:
            new = new.replace(ours, everybodys)
        if path.suffix == '.md':
            new = unlink_missing(out, path, new)
        if new != text:
            path.write_text(new, encoding='utf-8')
        found += [f'{name}:{number}: {line.strip()[:150]}' for number, line in enumerate(new.splitlines(), 1) if PRIVATE.search(line)]
    if found:
        raise SystemExit('STOP: not for the public:\n  ' + '\n  '.join(found))
    return sum(1 for p in out.rglob('*') if not p.is_dir())


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    target = Path(sys.argv[1]).resolve()
    if target.exists():
        sys.exit(f'{target} exists already; choose a new folder')
    print(f'{export(target)} files in {target}. Read them before anything goes online.')
