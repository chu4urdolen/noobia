"""Runs one job on a Linux machine. Sent over SSH (or a pipe) by noobia-batch; nothing is installed.

stdin:  one JSON line (the request), then a tar of `tar_bytes` bytes with the input files, then nothing: an open stdin
        means "keep going", a closed one means "stop", so a lost connection never leaves a job behind.
stdout: a tar with result.json, stdout, stderr, and everything the job wrote to out/.

The job sees only /usr, its own folder, and an empty /tmp: no network, no home folders, no other processes. It runs at
the lowest priority on the machine's last `cores` cores. It is paused while the chip is too warm and stopped when the
machine's own switch (~/.config/noobia/batch-off) appears. Python 3.12 or newer (or a patched 3.11), standard library only.
"""
import glob
import io
import json
import os
import resource
import select
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time

SWITCH = os.path.expanduser("~/.config/noobia/batch-off")
CPU_SENSORS = ("coretemp", "k10temp", "zenpower", "cpu_thermal", "cpu-thermal", "x86_pkg_temp")
TEXT_LIMIT, OUT_LIMIT = 4 << 20, 64 << 20


def read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def chip_c():
    """Warmest CPU reading in C, or None when this machine shows none."""
    found = []
    for base, label, value in (("/sys/class/thermal/thermal_zone*", "type", "temp"), ("/sys/class/hwmon/hwmon*", "name", "temp*_input")):
        for folder in glob.glob(base):
            if read(folder + "/" + label) in CPU_SENSORS:
                found += [int(t) / 1000 for t in map(read, glob.glob(folder + "/" + value)) if t.lstrip("-").isdigit()]
    return max(found) if found else None


def free_mb():
    for line in read("/proc/meminfo").splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1]) // 1024
    return 0


def family(root):
    """Process ids below root, with their memory in MB."""
    children, memory = {}, {}
    for entry in os.listdir("/proc"):
        if entry.isdigit():
            fields = read(f"/proc/{entry}/stat").rpartition(")")[2].split()
            if len(fields) > 21:
                children.setdefault(int(fields[1]), []).append(int(entry))
                memory[int(entry)] = int(fields[21]) * resource.getpagesize() / (1 << 20)
    found, todo = [], [root]
    while todo:
        pid = todo.pop()
        found.append(pid)
        todo += children.get(pid, [])
    return found, sum(memory.get(p, 0) for p in found)


def signal_all(pids, number):
    for pid in pids:
        try:
            os.kill(pid, number)
        except OSError:
            pass


def sandbox(work, env, command, venv=None, gpu=False, share=None):
    args = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--proc", "/proc", "--dev", "/dev",
            "--tmpfs", "/tmp", "--ro-bind", "/usr", "/usr", "--bind", work, "/work", "--chdir", "/work"]
    for name in ("/bin", "/sbin", "/lib", "/lib64"):
        if os.path.islink(name):
            args += ["--symlink", os.readlink(name), name]
        elif os.path.isdir(name):
            args += ["--ro-bind", name, name]
    for name in ("/etc/alternatives", "/etc/ld.so.cache"):
        args += ["--ro-bind-try", name, name]
    path = "/usr/local/bin:/usr/bin:/bin"
    if venv:    # the machine's own maths libraries, read-only
        args += ["--ro-bind", venv, venv]
        path = venv + "/bin:" + path
    for name, folder in (share or {}).items():      # programs this machine offers, such as Piper, under the same name everywhere
        args += ["--ro-bind", os.path.expanduser(folder), "/share/" + name]
    if gpu:
        for name in glob.glob("/dev/nvidia*"):
            args += ["--dev-bind", name, name]
    for key, value in {"PATH": path, "HOME": "/work", "LANG": "C.UTF-8", **env}.items():
        args += ["--setenv", key, value]
    return args + ["--", *command]


def refusal(ask):
    """Why this machine does not want the job now, or None. A reason that starts with "for now" passes by itself."""
    if os.path.exists(SWITCH):
        return "switched off here (batch-off)"
    if not shutil.which("bwrap"):
        return "no sandbox here (bubblewrap is missing)"
    heat = chip_c()
    if heat is None:
        return "no CPU temperature readable"
    if heat >= ask["pause_c"]:
        return f"for now: chip at {heat:.0f} C"
    if free_mb() < ask["mem_mb"] + 512:
        return f"for now: only {free_mb()} MB memory free"
    return None


def run(ask, files, work):
    """Returns the result; stdout and stderr are in the folder above work."""
    with tarfile.open(fileobj=io.BytesIO(files)) as tar:
        tar.extractall(work, filter="data")
    os.makedirs(work + "/out", exist_ok=True)
    cores = sorted(os.sched_getaffinity(0))[-ask["cores"]:]

    def lower():
        os.nice(19)
        os.sched_setaffinity(0, cores)
        resource.setrlimit(resource.RLIMIT_FSIZE, (OUT_LIMIT * 4, OUT_LIMIT * 4))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    top = os.path.dirname(work)
    started, paused, pause_from, why = time.monotonic(), 0.0, None, None
    with open(top + "/stdout", "wb") as out, open(top + "/stderr", "wb") as err:
        job = subprocess.Popen(sandbox(work, ask["env"], ask["command"], ask.get("venv"), ask.get("gpu"), ask.get("share")), stdin=subprocess.DEVNULL, stdout=out, stderr=err, preexec_fn=lower)
        try:
            turn = 0
            while job.poll() is None:
                # A closed stdin wakes this at once; otherwise look around a few times a second, then every second.
                turn += 1
                if select.select([sys.stdin], [], [], min(1.0, 0.02 * turn))[0] and not os.read(0, 1):
                    why = "connection closed"
                    break
                if os.path.exists(SWITCH):
                    why = "switched off here (batch-off)"
                    break
                pids, used = family(job.pid)
                now, heat = time.monotonic(), chip_c()
                if pause_from is None and (heat is None or heat >= ask["pause_c"]):
                    signal_all(pids, signal.SIGSTOP)
                    pause_from = now
                    print("paused: " + ("no CPU temperature readable" if heat is None else f"chip at {heat:.0f} C"), file=sys.stderr, flush=True)
                elif pause_from is not None and heat is not None and heat <= ask["resume_c"]:
                    signal_all(reversed(pids), signal.SIGCONT)
                    paused, pause_from = paused + now - pause_from, None
                    print("going on", file=sys.stderr, flush=True)
                if used > ask["mem_mb"]:
                    why = f"over its memory limit ({used:.0f} of {ask['mem_mb']} MB)"
                    break
                if now - started > ask["wall_s"]:   # the machine's own limit; pauses count
                    why = f"over this machine's limit ({ask['wall_s']} s on the clock)"
                    break
                if pause_from is None and now - started - paused > ask["seconds"]:
                    why = f"over its time limit ({ask['seconds']} s)"
                    break
        finally:
            if job.poll() is None:
                signal_all(family(job.pid)[0], signal.SIGKILL)
            job.wait()
    if pause_from is not None:
        paused += time.monotonic() - pause_from
    return {"exit": job.returncode, "stopped": why, "seconds": round(time.monotonic() - started - paused, 2), "paused": round(paused, 1)}


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))
    signal.signal(signal.SIGHUP, lambda *_: sys.exit(1))
    ask = json.loads(sys.stdin.buffer.raw.readline() if hasattr(sys.stdin.buffer, "raw") else sys.stdin.buffer.readline())
    files = bytearray()     # bytes would be copied again for every piece
    while len(files) < ask["tar_bytes"]:
        piece = os.read(0, min(1 << 20, ask["tar_bytes"] - len(files)))
        if not piece:
            return
        files += piece
    why = refusal(ask)
    with tempfile.TemporaryDirectory(prefix="noobia-batch-", dir="/var/tmp") as top:
        work = top + "/work"
        os.mkdir(work)
        result = {"refused": why} if why else run(ask, files, work)
        if result.get("stopped") in ("connection closed",):
            return
        if (result.get("stopped") or "").startswith("switched off"):
            result = {"refused": result["stopped"]}
        size = sum(os.lstat(os.path.join(d, f)).st_size for d, _, names in os.walk(work + "/out") for f in names)
        if size > OUT_LIMIT:
            result["stopped"] = f"out/ is too big ({size >> 20} MB, limit {OUT_LIMIT >> 20})"
        with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
            def add(name, data):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            add("result.json", json.dumps(result).encode())
            if "refused" not in result:
                for name in ("stdout", "stderr"):
                    with open(f"{top}/{name}", "rb") as f:
                        add(name, f.read(TEXT_LIMIT))
                if size <= OUT_LIMIT:
                    tar.add(work + "/out", "out")


if __name__ == "__main__":
    main()
