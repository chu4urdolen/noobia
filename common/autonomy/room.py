#!/usr/bin/env python3
"""A room for code that somebody else wrote: it sees the system's programs, one workspace, and nothing more.

    room = Room(workspace, brain=Brain(url, key))      # brain is optional
    result = room.run(["codex", "exec", ...], limit_s=900)

Inside there is no home, no /noobia, no /run, no credentials and no network. Outside programs and processes cannot be seen. The workspace can
be written, but its `.git` cannot (a changed Git configuration would run commands outside, the next time somebody uses Git there).

If the work needs a mind, `Brain` gives it one without giving it the key: outside the room a small gate accepts only `POST /v1/responses`,
adds the key and passes it on to the one address it was made for. Inside, the same gate answers on http://127.0.0.1:8080/v1 .

Limits: time, processors, number of processes, memory (each process, and all together), size of each file and of the workspace. Memory and
workspace totals are looked at every second, so they can be exceeded for a moment. Needs bubblewrap and a systemd user session; no root.

What this is not: a virtual machine. The kernel is shared, and what a mind is asked can carry anything that lies in the workspace to it.
Written for Rose's boundaries of 2026-12-24 (rose/code). Tests: test_room.py, which tries to get out.
"""
from __future__ import annotations

import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit

INSIDE_PORT = 8080
SOCKET = "/room/brain.sock"
MB = 1024 * 1024


class Brain:
    """The gate. It lives outside the room and is the only thing that holds the key."""

    def __init__(self, url: str, key: str, path: str = "/v1/responses", timeout: float = 600):
        self.to, self.key, self.path, self.timeout = urlsplit(url), key, path, timeout
        self.asked = self.refused = 0
        self.places = threading.BoundedSemaphore(4)     # questions at once: their bodies lie in memory outside the room's limits (Banshee)

    def open(self, where: Path) -> ThreadingHTTPServer:
        gate = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def address_string(self):
                return "room"

            def refuse(self):
                gate.refused += 1
                self.send_error(403, "this gate only passes POST " + gate.path)

            do_GET = do_PUT = do_DELETE = do_HEAD = do_PATCH = do_OPTIONS = refuse

            def do_POST(self):
                with gate.places:
                    self.ask()

            def ask(self):
                length = self.headers.get("Content-Length", "")
                if self.path != gate.path or not length.isdigit() or int(length) > 32 * MB:
                    return self.refuse()
                body = self.rfile.read(int(length))
                gate.asked += 1
                kind = http.client.HTTPSConnection if gate.to.scheme == "https" else http.client.HTTPConnection
                link = kind(gate.to.hostname, gate.to.port, timeout=gate.timeout)
                self.close_connection = True
                try:
                    link.request("POST", gate.path, body, {"Content-Type": "application/json", "Accept": "text/event-stream",
                                                          "Authorization": "Bearer " + gate.key})
                    answer = link.getresponse()
                    self.send_response(answer.status)
                    self.send_header("Content-Type", answer.getheader("Content-Type", "application/json"))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    while piece := answer.read1(65536):
                        self.wfile.write(piece)
                        self.wfile.flush()
                except OSError:
                    pass                    # the room went away, or the mind did: the asker sees a broken answer
                finally:
                    link.close()

        class Server(ThreadingHTTPServer):
            address_family = socket.AF_UNIX
            daemon_threads = True

            def server_bind(self):
                self.socket.bind(self.server_address)
                self.server_name, self.server_port = "room", 0

        server = Server(str(where), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server


class Result:
    def __init__(self, code, output, ended, seconds):
        self.code, self.output, self.ended, self.seconds = code, output, ended, seconds     # ended: why it was stopped, or None


class Room:
    def __init__(self, workspace, *, brain: Brain | None = None, processes: int = 128, cpu_percent: int = 200, memory_mb: int = 3000,
                 file_mb: int = 200, workspace_mb: int = 1000, git: bool = False):
        self.workspace, self.brain, self.git = Path(workspace).resolve(), brain, git
        self.processes, self.cpu_percent, self.memory_mb = processes, cpu_percent, memory_mb
        self.file_mb, self.workspace_mb = file_mb, workspace_mb

    def walls(self, gate: Path | None) -> list[str]:
        """`git=True` is the other room, for recording the work: there `.git` can be written, and there is never a mind."""
        ws = str(self.workspace)
        args = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--cap-drop", "ALL",
                "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/sbin", "/sbin", "--symlink", "usr/lib", "/lib",
                "--symlink", "usr/lib64", "/lib64", "--ro-bind-try", "/etc/ld.so.cache", "/etc/ld.so.cache",
                "--ro-bind-try", "/etc/alternatives", "/etc/alternatives", "--proc", "/proc", "--dev", "/dev",
                "--size", str(256 * MB), "--tmpfs", "/tmp", "--size", str(256 * MB), "--tmpfs", "/home/room",
                "--bind", ws, "/work", "--chdir", "/work", "--dir", "/room", "--ro-bind", str(Path(__file__).resolve()), "/room/room.py"]
        if not self.git and (self.workspace / ".git").exists():
            args += ["--ro-bind", ws + "/.git", "/work/.git"]
        if gate:
            args += ["--bind", str(gate), SOCKET]
        for name, value in {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/home/room", "LANG": "C.UTF-8", "TMPDIR": "/tmp"}.items():
            args += ["--setenv", name, value]
        return args

    def run(self, command: list[str], *, limit_s: float, env: dict | None = None, stop=lambda: False) -> Result:
        """Never raises for what happens inside. `stop` is asked every half second."""
        if not self.git and not (self.workspace / ".git").exists() and self.brain:
            raise ValueError("a workspace that will be recorded with Git needs its .git before the room is opened")
        began, ended = time.monotonic(), None
        with tempfile.TemporaryDirectory(prefix="room-") as hall, tempfile.TemporaryFile() as output:
            gate = Path(hall) / "brain.sock" if self.brain else None
            server = self.brain.open(gate) if self.brain else None
            unit = f"room-{secrets.token_hex(6)}"
            args = ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit={unit}", f"--property=TasksMax={self.processes}",
                    f"--property=CPUQuota={self.cpu_percent}%", "prlimit", f"--data={self.memory_mb * MB}", f"--fsize={self.file_mb * MB}",
                    "--core=0", "--", *self.walls(gate)]
            for name, value in (env or {}).items():
                args += ["--setenv", name, value]
            args += ["--", "/usr/bin/python3", "-I", "/room/room.py", "inside", "bridge" if gate else "alone", *command]
            outside = {k: os.environ[k] for k in ("PATH", "HOME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS") if k in os.environ}
            outside.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
            process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, env=outside, cwd="/",
                                       start_new_session=True)
            looked = 0.0
            try:
                while True:
                    try:
                        process.wait(0.5)
                        break
                    except subprocess.TimeoutExpired:
                        pass
                    now = time.monotonic()
                    if stop():
                        ended = "stopped on request"
                    elif now - began > limit_s:
                        ended = f"stopped after the {limit_s:g} s limit"
                    elif now - looked > 1:
                        looked = now
                        ended = self.over(process.pid)
                    if ended:
                        break
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)      # bubblewrap dies, and with it everything that was in the room
                    process.wait()
                if server:
                    server.shutdown()
                    server.server_close()
            size = output.seek(0, os.SEEK_END)
            output.seek(max(0, size - 4 * MB))
            text = output.read().decode("utf-8", "replace")
        ended = ended or self.over(None)
        return Result(124 if ended else process.returncode, text, ended, round(time.monotonic() - began, 1))

    def over(self, pid: int | None) -> str | None:
        total = 0
        for folder, _, files in os.walk(self.workspace):
            for name in files:
                try:
                    total += os.lstat(os.path.join(folder, name)).st_blocks * 512
                except OSError:
                    pass
        if total > self.workspace_mb * MB:
            return f"stopped: the workspace holds more than {self.workspace_mb} MB"
        if pid is None:
            return None
        used = 0
        try:
            group = Path("/sys/fs/cgroup" + Path(f"/proc/{pid}/cgroup").read_text().strip().split("::", 1)[1])
            if not group.name.startswith("room-"):
                return None                     # systemd has not moved it into its own group yet
            for each in (group / "cgroup.procs").read_text().split():
                try:
                    used += int(Path(f"/proc/{each}/statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE")
                except OSError:
                    pass
        except (OSError, IndexError):
            return None
        return f"stopped: it used more than {self.memory_mb} MB of memory" if used > self.memory_mb * MB else None


def missing() -> list[str]:
    return [name for name in ("bwrap", "systemd-run", "prlimit") if not shutil.which(name)]


def _inside(kind: str, command: list[str]) -> int:
    if kind == "bridge":
        listener = socket.create_server(("127.0.0.1", INSIDE_PORT))

        def carry(a, b):
            try:
                while piece := a.recv(65536):
                    b.sendall(piece)
            except OSError:
                pass
            finally:
                try:
                    b.shutdown(socket.SHUT_WR)
                except OSError:
                    pass

        def serve():
            while True:
                near, _ = listener.accept()
                far = socket.socket(socket.AF_UNIX)
                far.connect(SOCKET)
                for pair in ((near, far), (far, near)):
                    threading.Thread(target=carry, args=pair, daemon=True).start()

        threading.Thread(target=serve, daemon=True).start()
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, check=False).returncode
    except OSError as exc:
        print(f"could not start: {exc}")
        return 127


if __name__ == "__main__":
    if sys.argv[1:2] == ["inside"]:
        sys.exit(_inside(sys.argv[2], sys.argv[3:]))
    sys.exit("this is a module; see its first lines")
