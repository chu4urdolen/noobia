"""A program that stays loaded between tasks, such as Piper with Rose's voice. Started by batch.py when a task wants it; leaves after `idle_s`.

The program (hosts.json, `helpers`) reads one JSON line {"text": ..., "output_file": ...} per request and prints one line when the file is written:
Piper's --json-input. It sits in the same sandbox as every task and works on one request at a time. Only for machines that are `local`.

    helper.py HOST NAME SOCKET          the helper
    ask(socket, ...)                    one request, from batch.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner  # noqa: E402

MAX_OUT = 64 << 20


def receive(connection: socket.socket) -> dict:
    with connection.makefile("rb") as stream:
        line = stream.readline(1 << 20)
        if not line:
            raise ConnectionError("the helper closed the connection")
        answer = json.loads(line)
        answer["data"] = stream.read(answer.get("bytes", 0))
        return answer


def ask(path: Path, text: str, seconds: float, pause_c: float, resume_c: float, start) -> dict:
    """{'data', 'seconds', 'paused'} or {'stopped'} or {'refused'}. `start` starts the helper when none is listening."""
    end, why = time.monotonic() + 15, "nobody is listening"
    while time.monotonic() < end:
        with socket.socket(socket.AF_UNIX) as connection:
            try:
                connection.connect(str(path))
            except OSError:
                start()
                time.sleep(0.02)
                continue
            try:
                connection.sendall(json.dumps({"text": text, "seconds": seconds, "pause_c": pause_c, "resume_c": resume_c}).encode() + b"\n")
                return receive(connection)
            except (OSError, ValueError) as error:
                # A helper answers even when its program crashes. No answer: it was just leaving and never saw this request, so ask a fresh one.
                why = str(error)
                time.sleep(0.05)
    return {"stopped": f"the helper does not answer: {why}"}


def work(program: subprocess.Popen, folder: str, request: dict, number: int, gone) -> dict:
    """One request. Pauses the program while the chip is too warm; `stopped` means that the program must not be used again."""
    if os.path.exists(runner.SWITCH):
        return {"refused": "switched off here (batch-off)"}
    heat = runner.chip_c()
    if heat is None:
        return {"refused": "no CPU temperature readable"}
    if heat >= request["pause_c"]:
        return {"refused": f"for now: chip at {heat:.0f} C"}
    name = f"out/{number}"
    program.stdin.write(json.dumps({"text": request["text"], "output_file": name}).encode() + b"\n")
    started, paused, pause_from = time.monotonic(), 0.0, None
    while not select.select([program.stdout], [], [], 0.2)[0]:
        now, heat = time.monotonic(), runner.chip_c()
        if gone():
            return {"stopped": "cancelled"}
        if pause_from is None and (heat is None or heat >= request["pause_c"]):
            runner.signal_all(runner.family(program.pid)[0], signal.SIGSTOP)
            pause_from = now
        elif pause_from is not None and heat is not None and heat <= request["resume_c"]:
            runner.signal_all(reversed(runner.family(program.pid)[0]), signal.SIGCONT)
            paused, pause_from = paused + now - pause_from, None
        if pause_from is None and now - started - paused > request["seconds"]:
            return {"stopped": f"over its time limit ({request['seconds']} s)"}
    if not program.stdout.readline():
        return {"stopped": "the program ended"}
    path = Path(folder, name)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_OUT:
        return {"stopped": "the program left no usable file"}
    data = path.read_bytes()
    path.unlink()
    return {"data": data, "seconds": round(time.monotonic() - started - paused, 2), "paused": round(paused, 1)}


def main(host_name: str, name: str, path: str) -> None:
    import batch
    host = batch.hosts()[host_name]
    me = host["helpers"][name]
    cores = sorted(os.sched_getaffinity(0))[-host["cores"]:]
    os.sched_setaffinity(0, cores)
    server = socket.socket(socket.AF_UNIX)
    with socket.socket(socket.AF_UNIX) as probe:
        if probe.connect_ex(path) == 0:
            return      # another helper is already here, for example one that took long to start
    Path(path).unlink(missing_ok=True)      # left behind by one that was killed
    with tempfile.TemporaryDirectory(prefix="noobia-batch-", dir="/var/tmp") as folder:
        os.mkdir(folder + "/out")
        share = {n: host["share"][n] for n in me["needs"]}
        program = subprocess.Popen(runner.sandbox(folder, {}, me["start"], share=share), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        server.bind(path)
        inode = os.stat(path).st_ino
        server.listen(64)
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
        try:
            number = 0
            while select.select([server], [], [], me["idle_s"])[0]:
                connection = server.accept()[0]
                with connection:
                    try:
                        connection.settimeout(5)
                        request = json.loads(connection.makefile("rb").readline(1 << 20))
                    except (OSError, ValueError):
                        continue        # only a knock, to see whether someone is here
                    number += 1
                    try:
                        answer = work(program, folder, request, number,
                                      lambda: bool(select.select([connection], [], [], 0)[0]) and not connection.recv(1, socket.MSG_PEEK))
                    except (OSError, ValueError) as error:      # also a program that has died
                        answer = {"stopped": f"{type(error).__name__}: {error}"}
                    data = answer.pop("data", b"")
                    try:
                        connection.sendall(json.dumps({**answer, "bytes": len(data)}).encode() + b"\n" + data)
                    except OSError:
                        pass
                    if "stopped" in answer:
                        break       # the next task starts a fresh one
        finally:
            if os.path.exists(path) and os.stat(path).st_ino == inode:
                os.unlink(path)
            server.close()
            runner.signal_all(runner.family(program.pid)[0], signal.SIGKILL)
            program.wait()


if __name__ == "__main__":
    main(*sys.argv[1:4])
