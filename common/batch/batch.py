#!/usr/bin/env python3
"""noobia-batch: hand in many calculations, or a chain of them; Noobia's idle machines work on them.

    noobia-batch submit [options] -- COMMAND ARGS      run a command; {i} becomes the task's number
    noobia-batch submit --board PROGRAM.asm [options]  run a program in the ESP32 virtual machine
        --array 1-100      one task per number        --file PATH   send a file or folder along (repeatable)
        --cpus N           cores per task (1)         --mem MB      memory per task (500)
        --time SECONDS     time per task (600, or the machine's limit)
        --work SECONDS     your guess how long one task takes on Nexus (10); decides whether a slow machine is worth it
        --on NAME          only on this machine       --gpu         needs the graphics card
        --name TEXT        a name for the job         --by NAME     who you are
    noobia-batch status [JOB]      all jobs, or one job's tasks
    noobia-batch result JOB        what the tasks printed, in order (--files: where their out/ files are)
    noobia-batch wait JOB [--timeout S]
    noobia-batch cancel JOB
    noobia-batch hosts             the machines, their terms, and how fast they are
    noobia-batch measure NAME      measure a machine and its connection again (about 5 s of work there)
Add --json for structured output. Exit 0 ok, 1 tasks failed, 2 wrong usage, 3 not finished yet.

A command runs in a sandbox without network: it sees /usr, the files you sent, and an empty out/ folder whose contents come back.

Chains, in Python ("run B when A is done"; B finds A's results in in/A/):

    from batch import Work
    work = Work("voice", by="Rose")
    speech = work.task("speech", ["python3", "speak.py"], files=["speak.py"])
    work.task("effects", ["python3", "effects.py"], files=["effects.py"], after=[speech])
    job = work.submit(); job.wait(); print(job.tasks())

The same chain for many things, one after another, like Rose's sentences: flow.py.

The queue is HyperQueue (common/runtime/hyperqueue). Its server and one worker per machine all run on Nexus; a worker reaches its
machine over SSH, or over NRP/1 for an ESP32 board.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tarfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board  # noqa: E402
import helper as helpers  # noqa: E402

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
STATE = Path(os.environ.get("NOOBIA_BATCH_STATE", NOOBIA / "common/private/batch"))
HOSTS = Path(os.environ.get("NOOBIA_BATCH_HOSTS", HERE / "hosts.json"))
HQ = NOOBIA / "common/runtime/hyperqueue/hq"
MAX_TASKS, MAX_INPUT, TRIES = 10000, 64 << 20, 3
URGENT_S = 10      # the longest urgent task (Tom, 2026-12-08: short, urgent work like speech may run on a warm chip, up to 90 C on Nexus)
REST_S = float(os.environ.get("NOOBIA_BATCH_REST", 60))   # how long a machine that refused or vanished is left alone
BOOT = "import os,sys\nn=%d;b=b''\nwhile len(b)<n:\n p=os.read(0,n-len(b))\n if not p: sys.exit(1)\n b+=p\nexec(compile(b,'noobia-batch-runner','exec'))"
OVER = ("finished", "failed", "canceled", "aborted")


def hosts() -> dict:
    return json.loads(HOSTS.read_text())


def speeds() -> dict:
    try:
        return json.loads((STATE / "speed.json").read_text())
    except (OSError, ValueError):
        return {}


# ---- HyperQueue ------------------------------------------------------------------------------------------------

def hq(*args, check: bool = True):
    """Ask HyperQueue; its JSON answer, or None."""
    done = subprocess.run([HQ, "--server-dir", STATE / "server", "--output-mode", "json", *map(str, args)], capture_output=True, text=True, timeout=60)
    if done.returncode:
        if check:
            raise OSError(f"HyperQueue: {(done.stderr or done.stdout).strip()[-300:]}")
        return None
    return json.loads(done.stdout) if done.stdout.strip() else {}


def spawn(log: str, *args) -> None:
    with open(STATE / log, "ab") as out:
        subprocess.Popen([HQ, "--server-dir", STATE / "server", *map(str, args)], stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                         start_new_session=True, cwd=STATE)


def resting(name: str) -> bool:
    try:
        return time.time() - (STATE / f"rest-{name}").stat().st_mtime < REST_S
    except OSError:
        return False


def ensure(names) -> None:
    """Have the server running, and a worker for each of these machines that may work now. Every command calls this, so a
    server or worker that was killed (or a restart of Nexus) is repaired by the next one; the journal keeps the jobs."""
    if not HQ.exists():
        raise OSError("HyperQueue is missing; common/runtime/install.sh batch builds it")
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(STATE / "ensure.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if hq("server", "info", check=False) is None:
            spawn("server.log", "server", "start", "--host", "127.0.0.1", "--journal", STATE / "journal")
            end = time.monotonic() + 15
            while hq("server", "info", check=False) is None:
                if time.monotonic() > end:
                    raise OSError(f"HyperQueue does not start; see {STATE}/server.log")
                time.sleep(0.1)
        there = {w["configuration"]["hostname"] for w in hq("worker", "list")}
        machines = hosts()
        for name in sorted(set(names) - there):
            host = machines.get(name)
            if not host or host["mode"] == "off" or resting(name):
                continue
            offer = [f"on/{name}=sum({host['jobs']})"] + ([f"mem=sum({host['mem_mb']})"] if "mem_mb" in host else []) + (["gpu=sum(1)"] if host.get("gpu") else [])
            spawn(f"worker-{name}.log", "worker", "start", "--hostname", name, "--cpus", host.get("cores", host["jobs"]), "--detect-resources", "none",
                  *(x for o in offer for x in ("--resource", o)), "--idle-timeout", "10m", "--on-server-lost", "stop")
        if set(names) - there:
            time.sleep(0.3)


def leave_alone(name: str) -> None:
    """This machine does not want or cannot work: end its worker. HyperQueue gives its tasks to others, or keeps them waiting."""
    (STATE / f"rest-{name}").touch()
    for worker in hq("worker", "list"):
        if worker["configuration"]["hostname"] == name:
            hq("worker", "stop", worker["id"], check=False)


# ---- choosing machines -----------------------------------------------------------------------------------------

def fits(host: dict, name: str, task: dict) -> bool:
    """May this machine ever take this task?"""
    if host["mode"] == "off" or (host["mode"] == "trial" and task["on"] != name) or (task["on"] and task["on"] != name):
        return False
    if host["driver"] != task["kind"] or task["seconds"] > host["wall_s"] or (task["gpu"] and not host.get("gpu")) or set(task["needs"]) - {*host.get("share", {}), *host.get("has", []), *host.get("helpers", {})}:
        return False
    return task["kind"] == "board" or (task["cpus"] <= host["cores"] and task["mem_mb"] <= host["mem_mb"])


def rank(able: list[str], machines: dict, task: dict, count: int) -> list[str]:
    """Machines by expected finish of one task: sending plus calculating. A machine that would still be busy with its first
    task when the fastest one has finished them all is left out."""
    speed = speeds()
    fast = max((speed[n]["core"] for n in speed), default=1)

    def finish(name):
        known = speed.get(name, {"core": fast, "start_s": 0, "mb_s": 1000})
        return known["start_s"] + task["bytes"] / 1e6 / known["mb_s"] + task["work"] * fast / known["core"]
    order = sorted(able, key=finish)
    best = order[0]
    at_once = machines[best]["jobs"] if task["kind"] == "board" else min(machines[best]["jobs"], machines[best]["cores"] // task["cpus"])
    alone = finish(best) * -(-count // at_once)
    return [n for n in order if n == best or finish(n) <= alone]


# ---- handing in ------------------------------------------------------------------------------------------------

def pack(paths, extra: dict) -> bytes:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        for path in map(Path, paths):
            if not path.exists():
                raise ValueError(f"no such file: {path}")
            if path.resolve().name in ("out", "in", ""):
                raise ValueError("files and folders named in or out would collide with the job's own folders")
            tar.add(path.resolve(), path.resolve().name)
        for name, content in extra.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    if data.tell() > MAX_INPUT:
        raise ValueError(f"the files are {data.tell() >> 20} MB; the limit is {MAX_INPUT >> 20} MB")
    return data.getvalue()


class Work:
    """Tasks that belong together. task() returns the task's number for `after`; submit() hands everything in."""

    def __init__(self, name: str, by: str = "Noob"):
        self.name, self.by, self._tasks, self._inputs, self._packed = name, by, [], {}, {}

    def task(self, name: str, command=None, *, files=(), after=(), cpus=1, mem=500, seconds=None, work=10.0, on=None, gpu=False, program=None, count=1,
             data=None, behind=(), needs=(), turn=0, rename=None, urgent=False, helper=None, output="result") -> int:
        """`after`: wait for these tasks and get their results; `behind`: only wait for them. `data`: {file name: bytes} to send along.
        `needs`: programs the machine must offer (`share` and `has` in hosts.json). `turn`: lower goes first within the job.
        `rename`: {task number: folder name in in/}, when the task's own name is not wanted there.
        `urgent`: at most 10 s long; may run on a warmer chip where the machine allows it (`urgent_c`).
        `helper`: a program that stays loaded (hosts.json) gets the text in data["item"] instead of a command; its file comes back as `output`.
        `count`: how many tasks like this one there are, so that slow machines are judged fairly."""
        machines = hosts()
        if on and on not in machines:
            raise ValueError(f"no machine named {on}; there are {', '.join(machines)}")
        if seconds is None and urgent:
            seconds = URGENT_S
        if urgent and seconds > URGENT_S:
            raise ValueError(f"an urgent task may take at most {URGENT_S} s")
        if helper:
            if command or files or after or program or gpu or set(data or {}) != {"item"}:
                raise ValueError("a helper takes only the text in data['item']")
            if "/" in output or output.startswith("."):
                raise ValueError("output is a plain file name")
            command, needs = [helper], [*needs, helper]
        if seconds is None:
            seconds = min(600, machines[on]["wall_s"]) if on else 600
        if min(cpus, mem, seconds) < 1 or work <= 0:
            raise ValueError("cpus, mem, time and work must be more than 0")
        if not name or "/" in name or name.startswith(".") or any(t["name"] == name for t in self._tasks):
            raise ValueError(f"every task needs its own plain name, not {name!r}")
        if any(not 0 <= a < len(self._tasks) for a in (*after, *behind)):
            raise ValueError("after: name tasks that were added before this one")
        task = {"name": name, "kind": "board" if program else "linux", "on": on, "seconds": seconds, "after": list(after), "behind": list(behind), "rename": {str(k): v for k, v in (rename or {}).items()}, "needs": list(needs), "turn": turn, "urgent": urgent, "helper": helper, "output": output, "gpu": gpu, "work": work, "bytes": 0}
        if program:
            if command or files or after or gpu:
                raise ValueError("a board program takes no command, files, graphics card or earlier results")
            board.build(program)
            task["program"] = program
        elif not command:
            raise ValueError("what should run? noobia-batch submit [options] -- COMMAND")
        else:
            key = (tuple(map(str, files)), tuple((data or {}).items()))
            if key not in self._packed:
                packed = pack(files, data or {})
                self._packed[key] = hashlib.sha256(packed).hexdigest()[:16]
                self._inputs[self._packed[key]] = packed
            task |= {"command": list(map(str, command)), "cpus": cpus, "mem_mb": mem, "input": self._packed[key], "bytes": len(self._inputs[self._packed[key]])}
        able = [n for n, h in machines.items() if fits(h, n, task)]
        if not able:
            raise ValueError("no machine may take this task: too big, too long, or switched off (see noobia-batch hosts)")
        task["hosts"] = rank(able, machines, task, count)
        self._tasks.append(task)
        if len(self._tasks) > MAX_TASKS:
            raise ValueError(f"at most {MAX_TASKS} tasks")
        return len(self._tasks) - 1

    def submit(self) -> "Job":
        if not self._tasks:
            raise ValueError("no tasks")
        (STATE / "jobs").mkdir(parents=True, exist_ok=True, mode=0o700)
        busy = sum(1 for job in jobs() if job.spec["by"] == self.by and job.open())
        number = max((int(p.name) for p in (STATE / "jobs").iterdir() if p.name.isdigit()), default=0)
        while True:
            number += 1
            try:
                (STATE / "jobs" / str(number)).mkdir()
                break
            except FileExistsError:
                pass
        folder = STATE / "jobs" / str(number)
        for name, data in self._inputs.items():
            (folder / f"input-{name}.tar").write_bytes(data)
        (folder / "spec.json").write_text(json.dumps({"name": self.name, "by": self.by, "created": time.time(), "tasks": self._tasks}))
        text = [f"name = {json.dumps(f'{number} {self.by}')}"]
        for i, task in enumerate(self._tasks):
            # A Noob with several open jobs waits behind one with none.
            text.append(f'[[task]]\nid = {i}\ncwd = {json.dumps(str(folder))}\nstdout = "none"\nstderr = "none"\npriority = {-busy * MAX_TASKS - task["turn"]}\ncrash_limit = "unlimited"\n'
                        f'command = {json.dumps([sys.executable, str(HERE / "batch.py"), "task", str(folder), str(i)])}\ndeps = {json.dumps(sorted({*task["after"], *task["behind"]}))}\n'
                        f'env = {{ {", ".join(f"{k} = {json.dumps(v)}" for k, v in os.environ.items() if k.startswith("NOOBIA") or k == "HOME")} }}')
            for name in task["hosts"]:
                need = {"cpus": task.get("cpus", 1), f"on/{name}": 1} | ({"mem": task["mem_mb"]} if "mem_mb" in task else {}) | ({"gpu": 1} if task["gpu"] else {})
                text.append(f'[[task.request]]\nresources = {{ {", ".join(f"{json.dumps(k)} = {v}" for k, v in need.items())} }}')
        (folder / "job.toml").write_text("\n".join(text) + "\n")
        ensure({n for t in self._tasks for n in t["hosts"]})
        (folder / "hq").write_text(str(hq("job", "submit-file", folder / "job.toml")["id"]))
        return Job(number)


class Job:
    def __init__(self, number: int):
        self.number, self.folder = number, STATE / "jobs" / str(number)
        if not (self.folder / "hq").exists():
            raise ValueError(f"no job {number}")
        self.spec = json.loads((self.folder / "spec.json").read_text())
        self.hq = int((self.folder / "hq").read_text())

    def tasks(self) -> list[dict]:
        """Every task with its state; a finished job is remembered on disk, so old jobs need no HyperQueue."""
        kept = self.folder / "end.json"
        if kept.exists():
            return json.loads(kept.read_text())
        answer = hq("job", "info", self.hq, check=False)
        states = {t["id"]: t for t in answer[0]["tasks"]} if answer else {}
        rows = []
        for i, task in enumerate(self.spec["tasks"]):
            known, folder = states.get(i, {}), self.folder / str(i)
            try:
                result = json.loads((folder / "result.json").read_text())
            except (OSError, ValueError):
                result = {}
            if known.get("state") == "running" and not result.get("why"):
                result["why"] = paused(folder)
            rows.append({"i": i, "name": task["name"], "state": known.get("state", "unknown"), "host": result.get("host"), "seconds": result.get("seconds"),
                         "paused": result.get("paused"), "exit": result.get("exit"), "why": result.get("why"), "started": result.get("started"), "ended": result.get("ended")})
        if rows and all(r["state"] in OVER for r in rows):
            new = kept.with_suffix(f".{os.getpid()}")
            new.write_text(json.dumps(rows))
            new.replace(kept)     # never half a file for someone else who looks
        return rows

    def open(self) -> int:
        return sum(t["state"] not in OVER for t in self.tasks())

    def keep_going(self) -> None:
        """Start again whatever is missing."""
        ensure({n for t in self.spec["tasks"] for n in t["hosts"]})

    def wait(self, timeout: float = 600) -> bool:
        end, look = time.monotonic() + timeout, 0.0
        while self.open():
            if time.monotonic() > end:
                return False
            if time.monotonic() > look:
                self.keep_going()
                look = time.monotonic() + min(5.0, REST_S)
            time.sleep(0.2)
        return True

    def cancel(self) -> int:
        count = self.open()
        self.keep_going()
        hq("job", "cancel", self.hq)
        return count

    def output(self, i: int, name: str = "stdout") -> str:
        path = self.folder / str(i) / name
        return path.read_text(errors="replace") if path.exists() else ""

    def files(self, i: int) -> list[str]:
        return sorted(str(f) for f in (self.folder / str(i) / "out").rglob("*") if f.is_file())


def paused(folder: Path) -> str | None:
    """Why a running task is standing still, as its runner says."""
    try:
        last = (folder / "runner.log").read_text(errors="replace").strip().rpartition("\n")[2]
    except OSError:
        return None
    return last if last.startswith("paused") else None


def jobs(limit: int = 20) -> list[Job]:
    folder = STATE / "jobs"
    numbers = sorted((int(p.parent.name) for p in folder.glob("*/hq")), reverse=True) if folder.exists() else []
    return [Job(n) for n in numbers[:limit]]


# ---- one task, started by HyperQueue on Nexus ------------------------------------------------------------------

def practice_board() -> str:
    """Build the practice board when its sources are newer than the program."""
    esp, program = NOOBIA / "esp/common", STATE / "practice-board"
    sources = [HERE / "board_sim.cpp", *(esp / "src" / f"{n}.cpp" for n in (
        "vm/noob_vm", "commands/noob_command_dispatcher", "core/noob_capability_registry", "protocol/noob_protocol", "syscalls/noob_native_registry"))]
    if not program.exists() or program.stat().st_mtime < max(s.stat().st_mtime for s in sources):
        new = program.with_suffix(f".{os.getpid()}")
        subprocess.run(["g++", "-std=c++17", "-O2", "-w", f"-I{esp}/tests/host", f"-I{esp}/src", *map(str, sources), "-o", str(new)],
                       check=True, capture_output=True, timeout=120)
        new.replace(program)
    return f"cmd:{program}"


def run_board(host: dict, task: dict, folder: Path) -> dict:
    try:
        where = practice_board() if host["connect"] == "practice" else host["connect"]
    except subprocess.SubprocessError as error:
        return {"refused": str(error)}
    # A process of its own, as in run_linux: when this one is ended, the pipe closes, and the helper stops and empties the board.
    helper = subprocess.Popen([sys.executable, HERE / "board.py"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    helper.stdin.write(json.dumps({"where": where, "code": board.build(task["program"]).hex(), "seconds": task["seconds"]}).encode() + b"\n")
    helper.stdin.flush()
    answer = helper.stdout.read()
    helper.wait()
    result = json.loads(answer) if answer else {"lost": "the board helper ended without an answer"}
    if "refused" in result or "lost" in result:
        return result
    (folder / "stdout").write_text(" ".join(map(str, result.pop("registers"))) + "\n")
    return result


def with_earlier_results(files: bytes, job: Path, spec: dict, task: dict) -> bytes:
    """Add in/NAME/ for every task this one waited for: its out/ files and its stdout."""
    if not task["after"]:
        return files
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        with tarfile.open(fileobj=io.BytesIO(files)) as old:
            for member in old:
                tar.addfile(member, old.extractfile(member) if member.isreg() else None)
        for i in task["after"]:
            name = f"in/{task['rename'].get(str(i), spec['tasks'][i]['name'])}"
            tar.add(job / str(i) / "out", name) if (job / str(i) / "out").exists() else None
            tar.add(job / str(i) / "stdout", f"{name}/stdout")
    return data.getvalue()


def heat_limits(host: dict, task: dict) -> dict:
    if task["urgent"] and "urgent_c" in host:
        return {"pause_c": host["urgent_c"], "resume_c": host["urgent_c"] - 3}
    return {"pause_c": host["pause_c"], "resume_c": host.get("resume_c", host["pause_c"] - 8)}


def run_helper(name: str, host: dict, task: dict, folder: Path, files: bytes) -> dict:
    """Let a loaded program do it; start the program if it is not there."""
    path = STATE / f"helper-{name}-{task['helper']}"

    def start():
        with open(STATE / "helper.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with socket.socket(socket.AF_UNIX) as probe:
                if probe.connect_ex(str(path)) == 0:
                    return      # someone else was faster
            with open(STATE / "helper.log", "ab") as log:
                subprocess.Popen([sys.executable, HERE / "helper.py", name, task["helper"], path], stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, cwd="/")
            end = time.monotonic() + 10
            while time.monotonic() < end:
                with socket.socket(socket.AF_UNIX) as probe:
                    if probe.connect_ex(str(path)) == 0:
                        return
                time.sleep(0.02)

    if host["connect"] != "local":
        return {"refused": "helpers work only on Nexus so far"}
    with tarfile.open(fileobj=io.BytesIO(files)) as tar:
        text = tar.extractfile("item").read().decode()
    answer = helpers.ask(path, text, task["seconds"], **heat_limits(host, task), start=start)
    if "refused" in answer:
        return {"refused": answer["refused"]}
    (folder / "out").mkdir()
    (folder / "stdout").touch()
    if "stopped" in answer:
        return {"exit": 1, "stopped": answer["stopped"], "seconds": 0}
    (folder / "out" / task["output"]).write_bytes(answer["data"])
    return {"exit": 0, "stopped": None, "seconds": answer["seconds"], "paused": answer["paused"]}


def run_linux(host: dict, task: dict, folder: Path, files: bytes) -> dict:
    runner = (HERE / "runner.py").read_bytes()
    request = {"command": task["command"], "env": {"NOOBIA_TASK": task["name"], "NOOBIA_CPUS": str(task["cpus"]), "OMP_NUM_THREADS": str(task["cpus"]), "OPENBLAS_NUM_THREADS": str(task["cpus"])},
               "cores": host["cores"], "mem_mb": task["mem_mb"], "seconds": task["seconds"], "wall_s": host["wall_s"], **heat_limits(host, task),
               "venv": host.get("venv"), "gpu": task["gpu"], "share": {n: f for n, f in host.get("share", {}).items() if n in task["needs"]}, "tar_bytes": len(files)}
    start = BOOT % len(runner)
    if host["connect"] == "local":
        command = ["python3", "-I", "-c", start]
    else:
        quoted = "'" + start.replace("'", "'\\''") + "'"
        command = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3",
                   host["connect"].removeprefix("ssh:"), f"python3 -I -c {quoted}"]
    with open(folder / "reply.tar", "w+b") as reply, open(folder / "runner.log", "wb") as log:
        # In a session of its own: when HyperQueue ends this process, only the pipe closes, and the runner stops the job and tidies up.
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=reply, stderr=log, start_new_session=True)
        try:
            process.stdin.write(runner + json.dumps(request).encode() + b"\n" + files)
            process.stdin.flush()
        except BrokenPipeError:
            pass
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


def run_task(job: Path, i: int) -> int:
    spec = json.loads((job / "spec.json").read_text())
    task, folder = spec["tasks"][i], job / str(i)
    name = task["hosts"][int(os.environ.get("HQ_RESOURCE_VARIANT") or 0)]
    files = with_earlier_results((job / f"input-{task['input']}.tar").read_bytes(), job, spec, task) if task["kind"] == "linux" else b""
    tries, waiting_for = job / f"lost-{i}", None

    def note(**what):
        new = folder / "result.new"
        new.write_text(json.dumps({"host": name, **what}))
        new.replace(folder / "result.json")

    while True:
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        host, started = hosts().get(name, {"mode": "off"}), time.time()
        note(started=started, why=waiting_for)     # while a warm machine is asked again and again, status still knows why
        if host["mode"] == "off":
            result = {"refused": "switched off in hosts.json"}
        else:
            try:
                result = run_board(host, task, folder) if task["kind"] == "board" else run_helper(name, host, task, folder, files) if task["helper"] else run_linux(host, task, folder, files)
            except Exception as error:  # noqa: BLE001 - the reason must reach whoever asks for the result
                result = {"lost": f"{type(error).__name__}: {error}"[:200]}
        if "refused" not in result and "lost" not in result:
            note(exit=result["exit"], seconds=result["seconds"], paused=result.get("paused", 0), why=result["stopped"], started=started, ended=time.time())
            return 0 if result["exit"] == 0 and not result["stopped"] else 1
        why = result.get("refused") or result["lost"]
        note(why=f"{name}: {why}", started=started)
        if why.startswith("for now"):     # warm, or short of memory: it passes
            waiting_for = f"{name}: {why}"
            time.sleep(min(1 if task["urgent"] else 10, REST_S))
            continue
        if "lost" in result:              # a job that kills machines must stop after a few
            with open(tries, "a") as f:
                f.write(f"{name}: {why}\n")
            if len(tries.read_text().splitlines()) >= TRIES:
                (STATE / f"rest-{name}").touch()
                return 1
        leave_alone(name)                 # ends this process too; HyperQueue hands the task out again
        time.sleep(30)
        return 1


# ---- commands --------------------------------------------------------------------------------------------------

MEASURE = """
import json, time
try:
    import numpy
except ImportError:
    numpy = None
def best(f):
    times = []
    for _ in range(3):
        t = time.perf_counter(); f(); times.append(time.perf_counter() - t)
    return min(times)
def count():
    n = 0
    for i in range(3000000): n += i * i % 7
out = {"core": round(3 / best(count), 2)}
if numpy is not None:
    a = numpy.ones((1000, 1000), numpy.float32)
    out["matrix_gflops"] = round(2 / best(lambda: a @ a), 1)
print(json.dumps(out))
"""


def measure(name: str, by: str) -> dict:
    """One core's speed (million loop steps per second), its matrix speed, the time to start a task, and the connection."""
    host = hosts().get(name)
    if not host or host["driver"] != "linux":
        raise ValueError(f"no Linux machine named {name}")
    blob = STATE / "blob"
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    blob.write_bytes(os.urandom(4_000_000))
    work = Work(f"measure {name}", by)
    first = work.task("speed", ["python3", "-c", MEASURE], on=name)
    second = work.task("start", ["true"], on=name, after=[first])
    work.task("send", ["true"], on=name, files=[blob], after=[second])
    job = work.submit()
    if not job.wait(150) or any(t["state"] != "finished" for t in job.tasks()):
        raise ValueError(f"could not measure {name}: " + "; ".join(t["why"] or job.output(t["i"], "stderr")[-200:] or t["state"] for t in job.tasks() if t["state"] != "finished"))
    took = [t["ended"] - t["started"] for t in job.tasks()]
    found = {**json.loads(job.output(0)), "start_s": round(took[1], 2), "mb_s": round(min(1000, 4 / max(took[2] - took[1], 0.004)), 1), "measured": time.strftime("%Y-%m-%d %H:%M")}
    (STATE / "speed.json").write_text(json.dumps({**speeds(), name: found}, indent=1))
    return found


def summary(job: Job) -> dict:
    rows, counts, where = job.tasks(), {}, {}
    for t in rows:
        counts[t["state"]] = counts.get(t["state"], 0) + 1
        if t["seconds"] is not None:
            where[t["host"]] = where.get(t["host"], 0) + 1
    ends, starts = [t["ended"] for t in rows if t["ended"]], [t["started"] for t in rows if t["started"]]
    return {"job": job.number, "name": job.spec["name"], "by": job.spec["by"], "tasks": counts, "on": where, "computed_s": round(sum(t["seconds"] or 0 for t in rows), 1),
            "took_s": round(max(ends) - min(starts), 1) if ends and starts else None, "why": sorted({t["why"] for t in rows if t["why"]})[:3], "open": job.open()}


def describe(row: dict) -> str:
    text = f"#{row['job']} {row['name']} ({row['by']}): " + ", ".join(f"{n} {s}" for s, n in sorted(row["tasks"].items()))
    if row["on"]:
        text += " | " + ", ".join(f"{h} {n}" for h, n in row["on"].items())
    if row["took_s"] is not None and not row["open"]:
        text += f" | {row['computed_s']} s of work in {row['took_s']} s"
    return text + "".join(f"\n    {w}" for w in row["why"])


def from_arguments(args) -> Job:
    first, _, last = (args.array or "0").partition("-")
    numbers = range(int(first), int(last or first) + 1)
    if not 0 < len(numbers) <= MAX_TASKS:
        raise ValueError(f"an array has 1 to {MAX_TASKS} tasks")
    if args.board and args.command:
        raise ValueError("a board program takes no command")
    program = Path(args.board).read_text() if args.board else None
    work = Work(args.name or (Path(args.board).stem if args.board else Path(args.command[0]).name if args.command else ""), args.by)
    for i in numbers:
        work.task(str(i), [a.replace("{i}", str(i)) for a in args.command], files=args.file, cpus=args.cpus, mem=args.mem, seconds=args.time, work=args.work,
                  on=args.on, gpu=args.gpu, program=program and program.replace("{i}", str(i)), count=len(numbers))
    return work.submit()


def show_hosts(as_json: bool) -> None:
    speed, machines = speeds(), hosts()
    if as_json:
        print(json.dumps({n: {**h, "speed": speed.get(n)} for n, h in machines.items()}))
        return
    for n, h in machines.items():
        print(f"{n:14} {h['mode']:6} {h['driver']:6} jobs {h['jobs']}" + (f", cores {h['cores']}, pause at {h['pause_c']} C" if "cores" in h else "") + f", at most {h['wall_s']} s" + (", graphics card" if h.get("gpu") else ""))
        if n in speed:
            s = speed[n]
            print(f"    speed {s['core']}" + (f", matrices {s['matrix_gflops']} GFLOP/s per core" if "matrix_gflops" in s else "") + f", starts in {s['start_s']} s, connection {s['mb_s']} MB/s ({s['measured']})")
        print(f"    {h['note']}")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["task"]:
        return run_task(Path(argv[1]), int(argv[2]))
    parser = argparse.ArgumentParser(prog="noobia-batch", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="do", required=True)
    me = os.environ.get("NOOBIA_AGENT", "Noob")
    s = commands.add_parser("submit")
    for flag, kind, default in (("--array", str, None), ("--board", str, None), ("--on", str, None), ("--name", str, None), ("--by", str, me),
                                ("--cpus", int, 1), ("--mem", int, 500), ("--time", int, None), ("--work", float, 10.0)):
        s.add_argument(flag, type=kind, default=default)
    s.add_argument("--gpu", action="store_true")
    s.add_argument("--file", action="append", default=[])
    s.add_argument("command", nargs="*")
    for name in ("status", "result", "wait", "cancel", "hosts", "measure"):
        p = commands.add_parser(name)
        if name in ("status", "result", "wait", "cancel"):
            p.add_argument("job", type=int, nargs="?" if name == "status" else None)
        if name == "wait":
            p.add_argument("--timeout", type=float, default=600)
        if name == "result":
            p.add_argument("--files", action="store_true")
        if name == "measure":
            p.add_argument("host")
            p.add_argument("--by", default=me)
    for p in commands.choices.values():
        p.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.do == "hosts":
            show_hosts(args.json)
            return 0
        if args.do == "measure":
            print(json.dumps(measure(args.host, args.by)))
            return 0
        if args.do == "submit":
            job = from_arguments(args)
            able = sorted({n for t in job.spec["tasks"] for n in t["hosts"]}, key=job.spec["tasks"][0]["hosts"].index)
            print(json.dumps({"job": job.number, "tasks": len(job.spec["tasks"]), "may_run_on": able}) if args.json
                  else f"job {job.number}: {len(job.spec['tasks'])} task(s), may run on {', '.join(able)}")
            return 0
        if args.do == "status" and args.job is None:
            found = jobs()
            for job in found:
                if job.open():
                    job.keep_going()
            rows = [summary(job) for job in found]
            print(json.dumps({"jobs": rows}) if args.json else "\n".join(map(describe, rows)) or "no jobs yet")
            return 0
        job = Job(args.job)
        if args.do == "cancel":
            count = job.cancel()
            print(json.dumps({"job": args.job, "cancelled": count}) if args.json else f"job {args.job}: {count} task(s) cancelled")
            return 0
        if args.do == "wait":
            job.wait(args.timeout)
        elif job.open():
            job.keep_going()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(json.dumps({"error": str(error)}) if getattr(args, "json", False) else f"noobia-batch: {error}")
        return 2
    row, tasks = summary(job), job.tasks()
    if args.do == "result":
        for t in tasks:
            t |= {"stdout": job.output(t["i"]), "stderr": job.output(t["i"], "stderr")[-2000:], "files": job.files(t["i"])}
        if args.json:
            print(json.dumps({**row, "results": tasks}))
        elif args.files:
            print("\n".join(f for t in tasks for f in t["files"]) or "no files came back")
        else:
            for t in tasks:
                sys.stdout.write(t["stdout"] if t["state"] == "finished" else f"[task {t['name']} {t['state']}: {t['why'] or t['stderr'].strip()[-300:] or 'exit %s' % t['exit']}]\n")
    elif args.json:
        print(json.dumps({**row, "results": tasks}))
    else:
        print(describe(row))
        if args.do == "status":
            for t in tasks[:60]:
                print(f"  {t['name']:>8} {t['state']:9} {t['host'] or '-':14}" + (f" {t['seconds']} s" if t["seconds"] is not None else "") + (f"  {t['why']}" if t["why"] else ""))
    return 3 if row["open"] else int(any(t["state"] != "finished" for t in tasks))


if __name__ == "__main__":
    raise SystemExit(main())
