#!/usr/bin/env python3
"""noobia-batch: hand in many small calculations; Noobia's idle machines work on them.

    noobia-batch submit [options] -- COMMAND ARGS      run a command; {i} becomes the task's number
    noobia-batch submit --board PROGRAM.asm [options]  run a program in the ESP32 virtual machine
        --array 1-100      one task per number        --file PATH   send a file or folder along (repeatable)
        --cpus N           cores per task (1)         --mem MB      memory per task (500)
        --time SECONDS     time per task (600, or the machine's limit)
        --on NAME     only on this machine
        --name TEXT        a name for the job         --by NAME     who you are
    noobia-batch status [JOB]      all jobs, or one job's tasks
    noobia-batch result JOB        what the tasks printed, in order (--files: where their out/ files are)
    noobia-batch wait JOB [--timeout S]
    noobia-batch cancel JOB
    noobia-batch hosts             the machines, how they may be used, and why
Add --json for structured output. Exit 0 ok, 1 tasks failed, 2 wrong usage, 3 not finished yet.

A command runs in a sandbox without network: it sees /usr, the files you sent, and an empty out/ folder whose contents come back.
"""

from __future__ import annotations

import argparse
from contextlib import closing
import fcntl
import io
import json
import os
from pathlib import Path
import queue
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import threading
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board  # noqa: E402

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
STATE = Path(os.environ.get("NOOBIA_BATCH_STATE", NOOBIA / "common/private/batch"))
HOSTS = Path(os.environ.get("NOOBIA_BATCH_HOSTS", HERE / "hosts.json"))
MAX_TASKS, MAX_INPUT, TRIES = 10000, 64 << 20, 3
REST_S = float(os.environ.get("NOOBIA_BATCH_REST", 60))   # how long a machine that refused or vanished is left alone
BOOT = "import os,sys\nn=%d;b=b''\nwhile len(b)<n:\n p=os.read(0,n-len(b))\n if not p: sys.exit(1)\n b+=p\nexec(compile(b,'noobia-batch-runner','exec'))"
SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, owner TEXT, spec TEXT, created REAL);
CREATE TABLE IF NOT EXISTS tasks (job INTEGER, i INTEGER, state TEXT DEFAULT 'waiting', host TEXT, tries INTEGER DEFAULT 0, exit INTEGER,
  seconds REAL, paused REAL, why TEXT, started REAL, ended REAL, PRIMARY KEY (job, i));
CREATE INDEX IF NOT EXISTS tasks_state ON tasks(state);
"""


def database() -> sqlite3.Connection:
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(STATE / "batch.db", timeout=20, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    return db


def hosts() -> dict:
    return json.loads(HOSTS.read_text())


def fits(host: dict, name: str, spec: dict) -> bool:
    """May this machine ever take this job?"""
    if host["mode"] == "off" or (host["mode"] == "trial" and spec["on"] != name) or (spec["on"] and spec["on"] != name):
        return False
    if host["driver"] != spec["kind"] or spec["seconds"] > host["wall_s"]:
        return False
    return spec["kind"] == "board" or (spec["cpus"] <= host["cores"] and spec["mem_mb"] <= host["mem_mb"])


# ---- running one task ------------------------------------------------------------------------------------------

def practice_board() -> str:
    """Build the practice board when its sources are newer than the program."""
    esp, program = NOOBIA / "esp/common", STATE / "practice-board"
    sources = [HERE / "board_sim.cpp", *(esp / "src" / f"{n}.cpp" for n in (
        "vm/noob_vm", "commands/noob_command_dispatcher", "core/noob_capability_registry", "protocol/noob_protocol", "syscalls/noob_native_registry"))]
    if not program.exists() or program.stat().st_mtime < max(s.stat().st_mtime for s in sources):
        new = program.with_suffix(f".{threading.get_ident()}")
        subprocess.run(["g++", "-std=c++17", "-O2", "-w", f"-I{esp}/tests/host", f"-I{esp}/src", *map(str, sources), "-o", str(new)],
                       check=True, capture_output=True, timeout=120)
        new.replace(program)
    return f"cmd:{program}"


def run_board(host: dict, spec: dict, i: int, folder: Path, stop: threading.Event) -> dict:
    try:
        where = practice_board() if host["connect"] == "practice" else host["connect"]
        result = board.run(where, board.build(spec["program"].replace("{i}", str(i))), spec["seconds"], stop.is_set)
    except (board.BoardError, subprocess.SubprocessError) as error:
        return {"refused": str(error)}
    (folder / "stdout").write_text(" ".join(map(str, result.pop("registers"))) + "\n")
    return result


def run_linux(host: dict, spec: dict, i: int, folder: Path, stop: threading.Event) -> dict:
    runner = (HERE / "runner.py").read_bytes()
    files = (folder.parent / "input.tar").read_bytes()
    request = {"command": [a.replace("{i}", str(i)) for a in spec["command"]], "env": {"NOOBIA_TASK": str(i), "NOOBIA_CPUS": str(spec["cpus"]), "OMP_NUM_THREADS": str(spec["cpus"])},
               "cores": host["cores"], "mem_mb": spec["mem_mb"], "seconds": spec["seconds"], "wall_s": host["wall_s"], "pause_c": host["pause_c"], "tar_bytes": len(files)}
    start = BOOT % len(runner)
    if host["connect"] == "local":
        command = ["python3", "-I", "-c", start]
    else:
        quoted = "'" + start.replace("'", "'\\''") + "'"
        command = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3",
                   host["connect"].removeprefix("ssh:"), f"python3 -I -c {quoted}"]
    with open(folder / "reply.tar", "w+b") as reply, open(folder / "runner.log", "wb") as log:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=reply, stderr=log)
        try:
            process.stdin.write(runner + json.dumps(request).encode() + b"\n" + files)
            process.stdin.flush()
        except BrokenPipeError:
            pass
        while process.poll() is None:
            if stop.wait(0.05):
                try:
                    process.stdin.close()   # the runner ends the job and tidies up
                except BrokenPipeError:
                    pass
                try:
                    process.wait(15)
                except subprocess.TimeoutExpired:
                    process.kill()
        process.wait()
        reply.seek(0)
        try:
            with tarfile.open(fileobj=reply) as tar:
                tar.extractall(folder, filter="data")
            result = json.loads((folder / "result.json").read_text())
        except (tarfile.TarError, OSError, ValueError):
            text = (folder / "runner.log").read_text(errors="replace").strip()
            result = {"lost": text.splitlines()[-1][:200] if text else "the machine went away"}
    for name in ("reply.tar", "result.json", "runner.log"):
        (folder / name).unlink(missing_ok=True)
    return result


# ---- the scheduler ---------------------------------------------------------------------------------------------

def next_task(db, name: str, host: dict, running: dict):
    """The next waiting task for this machine. The Noob with the fewest running tasks goes first, then the oldest job."""
    busy = {}
    for task in running.values():
        busy[task["owner"]] = busy.get(task["owner"], 0) + 1
    here = [t for t in running.values() if t["host"] == name]
    free = host.get("cores", 0) - sum(t["spec"].get("cpus", 0) for t in here)
    if len(here) >= host["jobs"]:
        return None
    jobs = db.execute("SELECT j.*, MIN(t.i) AS i FROM jobs j JOIN tasks t ON t.job=j.id WHERE t.state='waiting' GROUP BY j.id").fetchall()
    for job in sorted(jobs, key=lambda j: (busy.get(j["owner"], 0), j["id"])):
        spec = json.loads(job["spec"])
        if fits(host, name, spec) and (spec["kind"] == "board" or spec["cpus"] <= free):
            return job, spec
    return None


def schedule() -> int:
    """Hand out tasks until none are left. Started by submit; only one runs at a time."""
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(STATE / "scheduler.lock", "w") as lock, closing(database()) as db:
        for _ in range(100):
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:   # perhaps the old one is just leaving; if not, it sees our task
                time.sleep(0.1)
        else:
            return 0
        # A scheduler that died closed every connection, so nothing it started is still running.
        db.execute("UPDATE tasks SET state='waiting', host=NULL WHERE state='running'")
        running, finished, resting = {}, queue.Queue(), {}

        def work(key, host, spec, folder, stop):
            try:
                result = (run_board if spec["kind"] == "board" else run_linux)(host, spec, key[1], folder, stop)
            except Exception as error:  # noqa: BLE001 - one task's trouble must not end the others
                result = {"lost": f"{type(error).__name__}: {error}"[:200]}
            finished.put((key, result))

        while True:
            for (job, i), task in running.items():
                if db.execute("SELECT state FROM tasks WHERE job=? AND i=?", (job, i)).fetchone()["state"] == "cancelled":
                    task["stop"].set()
            try:
                machines = hosts()
            except ValueError:
                machines = {}   # someone is editing the file; look again in a moment
            for name, host in machines.items():
                while resting.get(name, 0) < time.monotonic() and (found := next_task(db, name, host, running)):
                    job, spec = found
                    key, folder = (job["id"], job["i"]), STATE / "jobs" / str(job["id"]) / str(job["i"])
                    if not db.execute("UPDATE tasks SET state='running', host=?, started=?, why=NULL WHERE job=? AND i=? AND state='waiting'",
                                      (name, time.time(), *key)).rowcount:
                        continue
                    shutil.rmtree(folder, ignore_errors=True)
                    folder.mkdir(parents=True)
                    stop = threading.Event()
                    running[key] = {"host": name, "spec": spec, "owner": job["owner"], "stop": stop}
                    threading.Thread(target=work, args=(key, host, spec, folder, stop), daemon=True).start()
            if not running and not db.execute("SELECT 1 FROM tasks WHERE state='waiting' LIMIT 1").fetchone():
                return 0
            try:
                key, result = finished.get(timeout=0.5)
            except queue.Empty:
                continue
            task = running.pop(key)
            if "refused" in result or "lost" in result:
                why = result.get("refused") or result["lost"]
                resting[task["host"]] = time.monotonic() + REST_S
                # A refusal costs nothing. A machine that vanished counts, so a job that kills machines stops after a few.
                db.execute("UPDATE tasks SET tries=tries+?, host=NULL, why=?, state=CASE WHEN tries+?>=? THEN 'failed' ELSE 'waiting' END "
                           "WHERE job=? AND i=? AND state='running'", ("lost" in result, f"{task['host']}: {why}", "lost" in result, TRIES, *key))
            else:
                good = result["exit"] == 0 and not result["stopped"]
                db.execute("UPDATE tasks SET state=?, exit=?, seconds=?, paused=?, why=?, ended=? WHERE job=? AND i=? AND state='running'",
                           ("done" if good else "failed", result["exit"], result["seconds"], result.get("paused", 0), result["stopped"], time.time(), *key))


def start_scheduler() -> None:
    with open(STATE / "scheduler.log", "ab") as log:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "schedule"], stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         start_new_session=True, cwd="/")


# ---- commands --------------------------------------------------------------------------------------------------

def pack(paths: list[str]) -> bytes:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        for path in map(Path, paths):
            if not path.exists():
                raise ValueError(f"no such file: {path}")
            if path.resolve().name in ("out", ""):
                raise ValueError("a file or folder named out would collide with the results folder")
            tar.add(path.resolve(), path.resolve().name)
    if data.tell() > MAX_INPUT:
        raise ValueError(f"the files are {data.tell() >> 20} MB; the limit is {MAX_INPUT >> 20} MB")
    return data.getvalue()


def submit(db, args) -> dict:
    first, _, last = (args.array or "0").partition("-")
    numbers = range(int(first), int(last or first) + 1)
    if not 0 < len(numbers) <= MAX_TASKS:
        raise ValueError(f"an array has 1 to {MAX_TASKS} tasks")
    machines = hosts()
    if args.on and args.on not in machines:
        raise ValueError(f"no machine named {args.on}; there are {', '.join(machines)}")
    if args.time is None:
        args.time = min(600, machines[args.on]["wall_s"]) if args.on else 600
    if min(args.cpus, args.mem, args.time) < 1:
        raise ValueError("--cpus, --mem and --time must be at least 1")
    spec = {"kind": "board" if args.board else "linux", "on": args.on, "seconds": args.time}
    if args.board:
        if args.command or args.file:
            raise ValueError("a board program takes no command and no files")
        spec["program"] = Path(args.board).read_text()
        for i in {numbers[0], numbers[-1]}:
            board.build(spec["program"].replace("{i}", str(i)))
    elif not args.command:
        raise ValueError("what should run? noobia-batch submit [options] -- COMMAND")
    else:
        spec |= {"command": args.command, "cpus": args.cpus, "mem_mb": args.mem}
    able = [n for n, h in machines.items() if fits(h, n, spec)]
    if not able:
        raise ValueError("no machine may take this job: too big, too long, or switched off (see noobia-batch hosts)")
    files = b"" if args.board else pack(args.file)
    db.execute("BEGIN IMMEDIATE")
    job = db.execute("INSERT INTO jobs (name, owner, spec, created) VALUES (?,?,?,?)",
                     (args.name or (Path(args.board).stem if args.board else Path(args.command[0]).name), args.by, json.dumps(spec), time.time())).lastrowid
    folder = STATE / "jobs" / str(job)
    folder.mkdir(parents=True)
    (folder / "input.tar").write_bytes(files)
    db.executemany("INSERT INTO tasks (job, i) VALUES (?,?)", ((job, i) for i in numbers))
    db.execute("COMMIT")
    start_scheduler()
    return {"job": job, "tasks": len(numbers), "may_run_on": able}


def overview(db, job: int | None = None) -> list[dict]:
    rows = []
    for j in db.execute("SELECT * FROM jobs" + (" WHERE id=?" if job else " ORDER BY id DESC LIMIT 20"), (job,) if job else ()):
        counts = dict(db.execute("SELECT state, COUNT(*) FROM tasks WHERE job=? GROUP BY state", (j["id"],)).fetchall())
        total = db.execute("SELECT SUM(seconds), MIN(started), MAX(ended) FROM tasks WHERE job=?", (j["id"],)).fetchone()
        where = dict(db.execute("SELECT host, COUNT(*) FROM tasks WHERE job=? AND host IS NOT NULL GROUP BY host", (j["id"],)).fetchall())
        why = [r[0] for r in db.execute("SELECT DISTINCT why FROM tasks WHERE job=? AND why IS NOT NULL LIMIT 3", (j["id"],))]
        rows.append({"job": j["id"], "name": j["name"], "by": j["owner"], "tasks": counts, "on": where, "computed_s": round(total[0] or 0, 1),
                     "took_s": round(total[2] - total[1], 1) if total[1] and total[2] else None, "why": why})
    if job and not rows:
        raise ValueError(f"no job {job}")
    return rows


def open_tasks(row: dict) -> int:
    return row["tasks"].get("waiting", 0) + row["tasks"].get("running", 0)


def describe(row: dict) -> str:
    text = f"#{row['job']} {row['name']} ({row['by']}): " + ", ".join(f"{n} {s}" for s, n in sorted(row["tasks"].items()))
    if row["on"]:
        text += " | " + ", ".join(f"{h} {n}" for h, n in row["on"].items())
    if row["took_s"] is not None and not open_tasks(row):
        text += f" | {row['computed_s']} s of work in {row['took_s']} s"
    return text + "".join(f"\n    {w}" for w in row["why"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="noobia-batch", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="do", required=True)
    s = commands.add_parser("submit")
    for flag, kind, default in (("--array", str, None), ("--board", str, None), ("--on", str, None), ("--name", str, None),
                                ("--by", str, os.environ.get("NOOBIA_AGENT", "Noob")), ("--cpus", int, 1), ("--mem", int, 500), ("--time", int, None)):
        s.add_argument(flag, type=kind, default=default)
    s.add_argument("--file", action="append", default=[])
    s.add_argument("command", nargs="*")
    for name in ("status", "result", "wait", "cancel", "hosts", "schedule"):
        p = commands.add_parser(name)
        if name in ("status", "result", "wait", "cancel"):
            p.add_argument("job", type=int, nargs="?" if name == "status" else None)
        if name == "wait":
            p.add_argument("--timeout", type=float, default=600)
        if name == "result":
            p.add_argument("--files", action="store_true")
    for p in commands.choices.values():
        p.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.do == "schedule":
        return schedule()
    if args.do == "hosts":
        machines = hosts()
        print(json.dumps(machines, indent=1) if args.json else "\n".join(
            f"{n:14} {h['mode']:6} {h['driver']:6} jobs {h['jobs']}" + (f", cores {h['cores']}, pause at {h['pause_c']} C" if "cores" in h else "") + f", at most {h['wall_s']} s\n    {h['note']}"
            for n, h in machines.items()))
        return 0
    with closing(database()) as db:
        try:
            if args.do == "submit":
                made = submit(db, args)
                print(json.dumps(made) if args.json else f"job {made['job']}: {made['tasks']} task(s), may run on {', '.join(made['may_run_on'])}")
                return 0
            if args.do == "cancel":
                overview(db, args.job)
                count = db.execute("UPDATE tasks SET state='cancelled', ended=? WHERE job=? AND state IN ('waiting','running')", (time.time(), args.job)).rowcount
                print(json.dumps({"job": args.job, "cancelled": count}) if args.json else f"job {args.job}: {count} task(s) cancelled")
                return 0
            end = time.monotonic() + (args.timeout if args.do == "wait" else 0)
            rows = overview(db, args.job)
            if any(open_tasks(r) for r in rows):
                start_scheduler()   # in case the last one was killed; a second one leaves by itself
            while args.do == "wait" and open_tasks(rows[0]) and time.monotonic() < end:
                time.sleep(0.2)
                rows = overview(db, args.job)
        except (ValueError, OSError) as error:
            print(json.dumps({"error": str(error)}) if args.json else f"noobia-batch: {error}")
            return 2
        tasks = [dict(t) for t in db.execute("SELECT * FROM tasks WHERE job=? ORDER BY i", (args.job,))] if args.job else []
        if args.do == "result":
            for t in tasks:
                folder = STATE / "jobs" / str(args.job) / str(t["i"])
                t["stdout"] = (folder / "stdout").read_text(errors="replace") if (folder / "stdout").exists() else ""
                t["stderr"] = (folder / "stderr").read_text(errors="replace")[-2000:] if (folder / "stderr").exists() else ""
                t["files"] = sorted(str(f) for f in (folder / "out").rglob("*") if f.is_file())
            if args.json:
                print(json.dumps({**rows[0], "results": tasks}))
            elif args.files:
                print("\n".join(f for t in tasks for f in t["files"]) or "no files came back")
            else:
                for t in tasks:
                    sys.stdout.write(t["stdout"] if t["state"] == "done" else f"[task {t['i']} {t['state']}: {t['why'] or t['stderr'].strip()[-300:] or 'exit %s' % t['exit']}]\n")
        elif args.json:
            print(json.dumps({"jobs": rows, "tasks": tasks} if args.job else {"jobs": rows}))
        else:
            print("\n".join(map(describe, rows)) or "no jobs yet")
            if args.do == "status" and args.job:
                for t in tasks[:60]:
                    print(f"  {t['i']:>5} {t['state']:9} {t['host'] or '-':14}" + (f" {t['seconds']} s" if t["seconds"] is not None else "") + (f"  {t['why']}" if t["why"] else ""))
        if not args.job:
            return 0
        return 3 if open_tasks(rows[0]) else int(any(rows[0]["tasks"].get(s) for s in ("failed", "cancelled")))


if __name__ == "__main__":
    raise SystemExit(main())
