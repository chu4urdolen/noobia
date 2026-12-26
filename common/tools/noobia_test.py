#!/usr/bin/env python3
"""noobia-test: run Noobia's unit tests, each file in a sandbox that cannot touch anything real.

    noobia-test                          every test_*.py in Git
    noobia-test common lynx/senses       only these folders or files
    noobia-test --json | --jobs N | --timeout SECONDS | --list

The sandbox (bwrap) has no network, so no test can reach Lynx or another machine. What a test writes into /noobia
goes to a throwaway layer and is gone afterwards; all other real files are read-only; /tmp and /run are empty and
private; other processes are invisible. NOOBIA_TEST_SANDBOX=1 is set, so a live test can skip itself.

Some services need the packages of a runtime in common/runtime. A file that fails because a module is missing is
tried again with the next runtime, and the result names the Python that was used.

Exit 0: everything passed. 1: something failed. 2: wrong usage or no sandbox.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia")).resolve()
RUNTIMES = {"system": Path("/usr/bin/python3"),
            **{name: NOOBIA / f"common/runtime/{name}-venv/bin/python" for name in ("forge", "vision", "web", "composer")},
            "speech": NOOBIA / "speech_to_text/.venv-py314/bin/python"}
NOT_OURS = re.compile(r"(^|/)(artifacts|sources|node_modules|workspace|private)/")
MISSING = re.compile(r"No module named '?([\w.]+)")


def test_files(wanted: list[str]) -> list[str]:
    listed = subprocess.run(["git", "-C", str(NOOBIA), "ls-files", "-co", "--exclude-standard", "--", "*test_*.py"],
                            capture_output=True, text=True, check=True).stdout.splitlines()
    files = sorted(f for f in listed if Path(f).name.startswith("test_") and not NOT_OURS.search(f) and (NOOBIA / f).is_file())
    if not wanted:
        return files
    chosen = set()
    for item in wanted:
        path = Path(item) if Path(item).is_absolute() else NOOBIA / item
        relative = os.path.relpath(path if path.exists() else Path.cwd() / item, NOOBIA)
        match = [f for f in files if f == relative or f.startswith(relative.rstrip("/") + "/") or relative == "."]
        if not match:
            raise ValueError(f"no tests in {item}")
        chosen.update(match)
    return sorted(chosen)


def sandbox(command: list[str]) -> list[str]:
    return ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", "/run",
            "--overlay-src", str(NOOBIA), "--tmp-overlay", str(NOOBIA), "--unshare-net", "--unshare-pid", "--unshare-ipc", "--die-with-parent", "--new-session",
            "--setenv", "PYTHONDONTWRITEBYTECODE", "1", "--setenv", "TMPDIR", "/tmp", "--setenv", "NOOBIA_TEST_SANDBOX", "1",
            "sh", "-c", '"$@"; exit $?', "sh", *command]  # a parent process that is not PID 1, as in real life


def attempt(file: str, python: Path, timeout: float) -> dict:
    path = NOOBIA / file
    command = [str(python), "-m", "unittest", "discover", "-s", str(path.parent), "-p", path.name]
    try:
        done = subprocess.run(sandbox(command), cwd=NOOBIA, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"state": "failed", "tests": 0, "why": [f"no end after {timeout:.0f} s"], "missing": None}
    text = (done.stdout + done.stderr).decode("utf-8", "replace")
    ran = re.findall(r"^Ran (\d+) tests?", text, re.M)
    tests = int(ran[-1]) if ran else 0
    if done.returncode == 0 or (tests == 0 and "NO TESTS RAN" in text):
        return {"state": "passed" if tests else "empty", "tests": tests, "why": [], "missing": None}
    failed = re.findall(r"^(?:FAIL|ERROR): (\S+)", text, re.M)
    reasons = re.findall(r"^(?:\w+\.)*\w*(?:Error|Exception|Interrupt)\b.*", text, re.M)
    why = [f"{name}: {reason[:200]}" for name, reason in zip(failed, reasons)] or failed or [text.strip()[-300:]]
    missing = MISSING.search(text)
    return {"state": "failed", "tests": tests, "why": why, "missing": missing and missing.group(1)}


def run_file(file: str, timeout: float) -> dict:
    started, first = time.monotonic(), None
    for name, python in RUNTIMES.items():
        if not python.exists():
            continue
        result = {"file": file, "python": name, **attempt(file, python, timeout)}
        first = first or result
        if result["state"] != "failed" or not result["missing"]:
            break
    # Missing everywhere: the system Python's answer is the useful one.
    best = first if result["state"] == "failed" and result["missing"] else result
    return {**best, "seconds": round(time.monotonic() - started, 1)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", nargs="*")
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--timeout", type=float, default=180)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--list", action="store_true", help="only name the test files")
    args = parser.parse_args()
    try:
        files = test_files(args.paths)
    except (ValueError, subprocess.CalledProcessError) as exc:
        print(f"noobia-test: {exc}")
        return 2
    if args.list:
        print("\n".join(files))
        return 0
    if not shutil.which("bwrap"):
        print("noobia-test: bwrap (package bubblewrap) is missing; tests do not run without the sandbox")
        return 2
    started = time.monotonic()
    with ThreadPoolExecutor(max(1, args.jobs)) as pool:
        results = list(pool.map(lambda f: run_file(f, args.timeout), files))
    failed = [r for r in results if r["state"] == "failed"]
    empty = [r["file"] for r in results if r["state"] == "empty"]
    summary = {"ok": not failed, "files": len(files), "failed_files": len(failed), "tests": sum(r["tests"] for r in results),
               "seconds": round(time.monotonic() - started)}
    if args.json:
        print(json.dumps({**summary, "empty": empty, "results": results}, ensure_ascii=False))
    else:
        for r in failed:
            print(f"FAILED {r['file']} ({r['python']} Python, {len(r['why'])} of {r['tests']} tests)")
            for why in r["why"][:5]:
                print(f"    {why}")
            if len(r["why"]) > 5:
                print(f"    and {len(r['why']) - 5} more")
        if empty:
            print("no unittest tests in: " + ", ".join(empty))
        print(f"{'OK' if not failed else 'FAILED'}: {len(files) - len(failed)} of {len(files)} files passed, "
              f"{summary['tests']} tests, {summary['seconds']} s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
