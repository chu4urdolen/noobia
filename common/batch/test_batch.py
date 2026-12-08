"""Tests for noobia-batch: real jobs in the real sandbox on this machine, with a state folder of their own."""

import io
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent
HQ = HERE.parent / "runtime/hyperqueue/hq"
sys.path.insert(0, str(HERE))
import board  # noqa: E402

NESTED = subprocess.run(["bwrap", "--unshare-all", "--ro-bind", "/", "/", "--proc", "/proc", "true"], capture_output=True).returncode == 0
LINUX = {"driver": "linux", "connect": "local", "mode": "on", "cores": 2, "jobs": 2, "mem_mb": 1000, "pause_c": 200, "wall_s": 600, "note": ""}


class Case(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.top = Path(self.folder.name)
        self.env = {**os.environ, "HOME": str(self.top), "NOOBIA_BATCH_STATE": str(self.top / "state"), "NOOBIA_BATCH_HOSTS": str(self.top / "hosts.json"),
                    "NOOBIA_BATCH_REST": "0.3", "NOOBIA_AGENT": "Tester"}
        self.hosts(Here=LINUX, Board={"driver": "board", "connect": "practice", "mode": "on", "jobs": 2, "wall_s": 600, "note": ""})

        self.addCleanup(self.end_everything)

    def queue(self, *args):
        return subprocess.run([HQ, "--server-dir", self.top / "state/server", *args], capture_output=True, text=True, timeout=30)

    def processes(self):
        """The HyperQueue processes of this test, never the real ones."""
        found = []
        for pid in subprocess.run(["pgrep", "-x", "hq"], capture_output=True, text=True).stdout.split():
            try:
                if str(self.top).encode() in Path(f"/proc/{pid}/cmdline").read_bytes():
                    found.append(int(pid))
            except OSError:
                pass
        return found

    def end_everything(self):
        if (self.top / "state/server").exists():
            self.queue("server", "stop")
            self.until(lambda: not self.processes(), 25)

    def hosts(self, **machines):
        (self.top / "hosts.json").write_text(json.dumps(machines))

    def batch(self, *args):
        done = subprocess.run([sys.executable, str(HERE / "batch.py"), *map(str, args)], env=self.env, capture_output=True, text=True, timeout=90)
        return done.returncode, done.stdout + done.stderr

    def submit(self, *args):
        code, text = self.batch("submit", *args)
        self.assertEqual(code, 0, text)
        return int(text.split(":")[0].split()[1])

    def finish(self, job):
        self.batch("wait", job, "--timeout", 40)
        return self.answer("result", job)

    def task(self, job):
        return self.answer("status", job)[0]

    def answer(self, *args):
        code, text = self.batch(*args, "--json")
        self.assertTrue(text.startswith("{") and '"results"' in text, f"exit {code}: {text[-1500:]}")
        return json.loads(text)["results"]

    def until(self, check, seconds=20):
        end = time.monotonic() + seconds
        while not check():
            self.assertLess(time.monotonic(), end, "waited too long")
            time.sleep(0.1)


class Boards(Case):
    def test_primes_on_the_real_vm_code(self):
        results = self.finish(self.submit("--board", HERE / "programs/count_primes.asm", "--array", "1-9"))
        self.assertEqual(sum(int(r["stdout"].split()[0]) for r in results), 1229 - 168)

    def test_hardware_calls_are_refused(self):
        for line in ("SYS r0, 100, r1", "SYS_MIXED r0, 100, hello"):
            with self.assertRaises(ValueError):
                board.build(line + "\nHALT")

    def test_endless_program_and_fault(self):
        (self.top / "loop.asm").write_text("again:\nJMP again\n")
        (self.top / "zero.asm").write_text("MOVI r1, 0\nDIV r0, r0, r1\nHALT\n")
        loop, zero = self.submit("--board", self.top / "loop.asm", "--time", 1), self.submit("--board", self.top / "zero.asm")
        self.assertIn("time limit", self.finish(loop)[0]["why"])
        self.assertIn("division by zero", self.finish(zero)[0]["why"])

    def test_cancel_empties_a_board_that_lives_on(self):
        """A real board goes on when a connection closes. Here one practice board stays behind a TCP port, like an ESP32."""
        self.finish(self.submit("--board", HERE / "programs/count_primes.asm", "--array", "1"))
        sim = subprocess.Popen([self.top / "state/practice-board"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        server = socket.create_server(("127.0.0.1", 0))

        def serve():
            while True:
                try:
                    client = server.accept()[0]
                except OSError:
                    return
                with client, client.makefile("rb") as lines:
                    for line in lines:
                        sim.stdin.write(line)
                        client.sendall(sim.stdout.readline())
        threading.Thread(target=serve, daemon=True).start()
        self.addCleanup(lambda: (server.shutdown(socket.SHUT_RDWR), server.close(), sim.kill(), sim.communicate()))
        where = f"tcp:127.0.0.1:{server.getsockname()[1]}"
        self.hosts(Real={"driver": "board", "connect": where, "mode": "on", "jobs": 1, "wall_s": 600, "note": ""})
        (self.top / "loop.asm").write_text("again:\nJMP again\n")
        job = self.submit("--board", self.top / "loop.asm")

        def state():
            line = board.Line(where)
            try:
                return line.ask("STATUS")
            finally:
                line.close()
        self.until(lambda: self.task(job)["started"])
        time.sleep(1.5)
        self.assertEqual(self.task(job)["state"], "running")
        self.batch("cancel", job)
        time.sleep(2.5)                 # the helper looks at least once a second
        self.assertIn("state=EMPTY", state())
        self.assertEqual(self.finish(self.submit("--board", HERE / "programs/count_primes.asm", "--array", "1"))[0]["stdout"].split()[0], "135")

    def test_board_with_its_own_program_is_left_alone(self):
        self.finish(self.submit("--board", HERE / "programs/count_primes.asm", "--array", "1"))
        line = board.Line(f"cmd:{self.top / 'state/practice-board'}")
        self.addCleanup(line.close)
        line.ask("LOAD 00")
        original, board.Line = board.Line, lambda where: line
        try:
            with self.assertRaisesRegex(board.BoardError, "program of its own"):
                board.run("x", b"\x00", 1)
        finally:
            board.Line = original


@unittest.skipUnless(NESTED, "no sandbox inside this sandbox")
class Linux(Case):
    def test_array_with_files_both_ways(self):
        (self.top / "add.py").write_text("import sys; open('out/n.txt','w').write(sys.argv[1]); print(int(sys.argv[1]) + 1)")
        results = self.finish(self.submit("--file", self.top / "add.py", "--array", "1-5", "--", "python3", "add.py", "{i}"))
        self.assertEqual([r["stdout"] for r in results], ["2\n", "3\n", "4\n", "5\n", "6\n"])
        self.assertEqual(Path(results[2]["files"][0]).read_text(), "3")

    def test_big_input_is_quick(self):
        (self.top / "big").write_bytes(bytes(60_000_000))
        result = self.finish(self.submit("--file", self.top / "big", "--", "wc", "-c", "big"))[0]
        self.assertEqual(result["stdout"], "60000000 big\n")
        self.assertLess(result["ended"] - result["started"], 5)

    def test_isolation(self):
        result = self.finish(self.submit("--file", HERE / "programs/isolation_check.py", "--", "python3", "isolation_check.py"))[0]
        self.assertEqual(result["state"], "finished", result["stdout"])
        self.assertIn("cores: 2 | priority: 19", result["stdout"])

    def test_limits_and_failure(self):
        slow = self.submit("--time", 1, "--", "sleep", "30")
        big = self.submit("--mem", 100, "--", "python3", "-c", "b=bytearray(400<<20); import time; time.sleep(20)")
        bad = self.submit("--", "sh", "-c", "echo oh no >&2; exit 7")
        self.assertIn("time limit", self.finish(slow)[0]["why"])
        self.assertIn("memory limit", self.finish(big)[0]["why"])
        result = self.finish(bad)[0]
        self.assertEqual((result["state"], result["exit"], result["stderr"]), ("failed", 7, "oh no\n"))
        self.assertIn("oh no", self.batch("result", bad)[1])

    def test_cancel_ends_the_process(self):
        mine = f"4321.{os.getpid()}"     # several test runs at once must not see each other's
        job = self.submit("--", "sleep", mine)
        alive = lambda: subprocess.run(["pgrep", "-fx", f"sleep {mine}"], capture_output=True).returncode == 0  # noqa: E731
        self.until(alive)
        self.batch("cancel", job)
        self.until(lambda: not alive())
        self.assertEqual(self.task(job)["state"], "canceled")

    def test_killed_queue_leaves_nothing_and_the_job_still_finishes(self):
        sleep = f"8.{os.getpid()}"
        job = self.submit("--", "sleep", sleep)
        alive = lambda: subprocess.run(["pgrep", "-fx", f"sleep {sleep}"], capture_output=True).returncode == 0  # noqa: E731
        self.until(alive)
        mine = self.processes()
        self.assertEqual(len(mine), 2)
        time.sleep(1)                       # the journal is written with a short delay
        for pid in mine:
            os.kill(pid, signal.SIGKILL)
        self.until(lambda: not alive(), 4)
        self.assertEqual(self.finish(job)[0]["state"], "finished")   # wait starts a new server from the journal

    def test_chain(self):
        chain = f"""
import sys; sys.path.insert(0, {str(HERE)!r})
from batch import Work
w = Work("chain", by="Tester")
a = w.task("a", ["sh", "-c", "echo first; echo data > out/file"])
b = w.task("b", ["sh", "-c", "sleep 1; cat in/a/stdout in/a/file"], after=[a])
c = w.task("c", ["sh", "-c", "sleep 1; echo side by side"], after=[a])
w.task("d", ["sh", "-c", "cat in/b/stdout in/c/stdout"], after=[b, c])
w.task("bad", ["false"]); w.task("never", ["true"], after=[4])
j = w.submit(); assert j.wait(30)
print(j.output(3), end=""); t = j.tasks(); print([x["state"] for x in t], max(t[1]["started"], t[2]["started"]) < min(t[1]["ended"], t[2]["ended"]))"""
        done = subprocess.run([sys.executable, "-c", chain], env=self.env, capture_output=True, text=True, timeout=60)
        lines = done.stdout.splitlines()
        self.assertEqual(lines[:3], ["first", "data", "side by side"], done.stderr)
        self.assertRegex(lines[3], r"\['finished', 'finished', 'finished', 'finished', 'failed', '(canceled|aborted)'\] True")

    def flow(self, body):
        code = f"""
import sys, time; sys.path.insert(0, {str(HERE)!r})
from flow import Flow, FlowError
f = Flow("line", by="Tester")
def span(d, step): x = d.facts(step); return x["started"], x["ended"]
def most(spans): return max(sum(a <= t < b for a, b in spans) for t, _ in spans)
""" + body
        done = subprocess.run([sys.executable, "-c", code], env=self.env, capture_output=True, text=True, timeout=80)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def test_flow_fork_order_and_limits(self):
        self.hosts(Here={**LINUX, "cores": 6, "jobs": 6})
        lines = self.flow("""
a = f.step("raw", ["sh", "-c", "sleep 0.6; tr a-z A-Z < item > out/raw"], at_once=1)
b = f.step("left", ["sh", "-c", "sleep 0.8; echo left; cat in/raw/raw"], after=a, at_once=2)
f.step("right", ["sh", "-c", "sleep 0.8; echo right; cat in/raw/raw"], after=[a])
got = []
for d in f.run(["one", "two", "three", "four"]):
    got.append((d, time.time())); print(d.number, d.text("left").split(), d.text("right").split(), d.file("raw", "raw").read_text())
ds = [d for d, _ in got]
print(most([span(d, "raw") for d in ds]), most([span(d, "left") for d in ds]) <= 2)
l, r = span(ds[0], "left"), span(ds[0], "right"); print(max(l[0], r[0]) < min(l[1], r[1]))        # the fork runs side by side
print(got[0][1] < span(ds[3], "raw")[1])                                                         # the first is handed over while the last is still being made
""")
        self.assertEqual(lines, ["0 ['left', 'ONE'] ['right', 'ONE'] ONE", "1 ['left', 'TWO'] ['right', 'TWO'] TWO", "2 ['left', 'THREE'] ['right', 'THREE'] THREE",
                                 "3 ['left', 'FOUR'] ['right', 'FOUR'] FOUR", "1 True", "True", "True"])

    def test_flow_failure_and_leaving_early(self):
        lines = self.flow("""
f.step("check", ["sh", "-c", "grep -v bad item || { echo no good >&2; exit 3; }"], at_once=1)
try:
    for d in f.run(["fine", "bad", "never"]): print(d.text("check").strip())
except FlowError as e: print(e)
g = Flow("early", by="Tester"); g.step("s", ["sh", "-c", "sleep 1"], at_once=1)
for d in g.run(range(5)): break
""" + "del d; import gc; gc.collect()\nprint(sorted({t['state'] for t in g.job.tasks()}))\n")
        self.assertEqual(lines[:2], ["fine", "check failed for item 1: no good"])
        self.assertEqual(lines[2], "['canceled', 'finished']")

    def test_needed_program_decides_the_machine(self):
        (self.top / "tools").mkdir()
        (self.top / "tools/word").write_text("hello")
        self.hosts(Without=LINUX, With={**LINUX, "share": {"tools": str(self.top / "tools")}})
        self.assertEqual(self.flow("""
f.step("s", ["cat", "/share/tools/word"], needs=["tools"])
for d in f.run(["x"]): print(d.text("s"), d.facts("s")["host"])
try: Flow("x").step("s", ["true"], after="nothing")
except ValueError as e: print(e)
"""), ["hello With", "s comes after nothing, which is not a step yet"])

    def test_helper_stays_loaded_and_recovers(self):
        (self.top / "tools").mkdir()
        (self.top / "tools/echo.py").write_text("""
import json, sys, time, uuid
me = uuid.uuid4().hex
for line in sys.stdin:
    ask = json.loads(line)
    if ask["text"] == "crash": raise SystemExit(1)
    if ask["text"] == "hang": time.sleep(60)
    open(ask["output_file"], "w").write(me + " " + ask["text"]); print("ready", flush=True)
""")
        self.hosts(Here={**LINUX, "share": {"tools": str(self.top / "tools")},
                         "helpers": {"echo": {"needs": ["tools"], "idle_s": 4, "start": ["python3", "/share/tools/echo.py"]}}})
        lines = self.flow("""
def go(*items, seconds=5):
    f = Flow("h", by="Tester"); f.step("s", helper="echo", output="said", at_once=1, seconds=seconds)
    try: return [d.file("s", "said").read_text().split() for d in f.run(items)]
    except FlowError as e: return str(e)
a, b = go("one", "two"); c, = go("three")
print(a[1], b[1], c[1], a[0] == b[0] == c[0])
print(go("crash")); d, = go("four"); print(d[1], d[0] != a[0])
print(go("hang", seconds=1)); e, = go("five"); print(e[1], e[0] != d[0])
f = Flow("h", by="Tester"); f.step("s", helper="echo", output="said", seconds=50); f.submit(["hang"]); time.sleep(1.5); f.job.cancel()
t = time.time(); g, = go("six"); print(g[1], g[0] != e[0], time.time() - t < 4)
""")
        self.assertEqual(lines[0], "one two three True")
        self.assertRegex(lines[1], "s failed for item 0: the program ended")
        self.assertEqual(lines[2], "four True")
        self.assertIn("over its time limit (1 s)", lines[3])
        self.assertEqual(lines[4:], ["five True", "six True True"])
        path = self.top / "state/helper-Here-echo"
        before = path.stat().st_ino
        second = subprocess.run([sys.executable, HERE / "helper.py", "Here", "echo", path], env=self.env, capture_output=True, timeout=3)
        self.assertEqual((second.returncode, path.stat().st_ino), (0, before))          # a second one leaves at once and takes nothing away
        self.until(lambda: not (self.top / "state/helper-Here-echo").exists(), 10)      # leaves when nobody needs it
        self.assertEqual(subprocess.run(["pgrep", "-f", f"helper.py Here echo {self.top}"], capture_output=True).returncode, 1)

    def test_switch_on_the_machine_wins(self):
        job = self.submit("--", "sleep", "3")
        self.until(lambda: self.task(job)["state"] == "running")
        switch = self.top / ".config/noobia/batch-off"
        switch.parent.mkdir(parents=True)
        switch.touch()
        self.until(lambda: "switched off" in (self.task(job)["why"] or ""))
        self.assertIn("switched off", self.task(job)["why"])
        switch.unlink()
        self.assertEqual(self.finish(job)[0]["state"], "finished")

    def test_hot_or_unreadable_machine_gets_nothing(self):
        self.hosts(Here={**LINUX, "pause_c": 1})
        job = self.submit("--", "true")
        self.until(lambda: self.task(job)["why"])
        self.assertRegex(self.task(job)["why"], r"chip at \d+ C|no CPU temperature")
        self.batch("cancel", job)

    def test_machine_that_vanishes_is_tried_three_times(self):
        self.hosts(Gone={**LINUX, "connect": "ssh:no-such-noob.invalid"})
        result = self.finish(self.submit("--", "true"))[0]
        self.assertEqual(result["state"], "failed")
        self.assertIn("no-such-noob", result["why"])
        self.assertEqual(len((self.top / f"state/jobs/1/lost-0").read_text().splitlines()), 3)

    def test_work_moves_to_another_machine(self):
        self.hosts(Gone={**LINUX, "connect": "ssh:no-such-noob.invalid"}, Here=LINUX)
        results = self.finish(self.submit("--array", "1-6", "--", "echo", "{i}"))
        self.assertEqual([(r["stdout"], r["host"]) for r in results], [(f"{i}\n", "Here") for i in range(1, 7)])

    def test_heat_pauses_and_the_clock_limit_counts_pauses(self):
        heat = self.top / "heat"
        source = (HERE / "runner.py").read_text()
        source = source.replace("\nif __name__", f"\ndef chip_c():\n    t = read({str(heat)!r})\n    return float(t) if t else None\n\nif __name__")

        said = open(self.top / "said", "w")
        self.addCleanup(said.close)

        def start(wall):
            heat.write_text("40")
            empty = io.BytesIO()
            tarfile.open(fileobj=empty, mode="w").close()
            ask = {"command": ["sleep", "2"], "env": {}, "cores": 1, "mem_mb": 200, "seconds": 10, "wall_s": wall, "pause_c": 70, "resume_c": 62, "tar_bytes": len(empty.getvalue())}
            process = subprocess.Popen([sys.executable, "-I", "-c", source], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=said, env=self.env)
            process.stdin.write(json.dumps(ask).encode() + b"\n" + empty.getvalue())
            process.stdin.flush()
            time.sleep(1)
            return process

        def result(process):
            with process, tarfile.open(fileobj=io.BytesIO(process.stdout.read())) as tar:
                return json.load(tar.extractfile("result.json"))

        process = start(30)
        heat.write_text("")     # the sensor disappears: pause
        time.sleep(2.5)
        heat.write_text("40")
        done = result(process)
        self.assertEqual((done["exit"], done["stopped"]), (0, None))
        self.assertGreater(done["paused"], 1)
        self.assertEqual((self.top / "said").read_text(), "paused: no CPU temperature readable\ngoing on\n")
        process = start(3)
        heat.write_text("90")   # stays hot
        self.assertIn("on the clock", result(process)["stopped"])


class Choosing(Case):
    def test_urgent_is_short_and_only_where_allowed(self):
        sys.path.insert(0, str(HERE))
        import batch
        warm, strict = {**LINUX, "pause_c": 85, "resume_c": 82, "urgent_c": 90}, {**LINUX, "pause_c": 70}
        self.assertEqual(batch.heat_limits(warm, {"urgent": True}), {"pause_c": 90, "resume_c": 87})
        self.assertEqual(batch.heat_limits(warm, {"urgent": False}), {"pause_c": 85, "resume_c": 82})
        self.assertEqual(batch.heat_limits(strict, {"urgent": True}), {"pause_c": 70, "resume_c": 62})      # Argus never allowed more
        real = json.loads((HERE / "hosts.json").read_text())
        self.assertEqual({n: h["urgent_c"] for n, h in real.items() if "urgent_c" in h}, {"Nexus": 90})     # Tom's word, for Nexus only
        with self.assertRaisesRegex(ValueError, "at most 10 s"):
            batch.Work("x").task("t", ["true"], urgent=True, seconds=11)

    def test_ranking(self):
        sys.path.insert(0, str(HERE))
        import batch
        machines = {"Slow": {**LINUX, "jobs": 1}, "Fast": {**LINUX, "cores": 4, "jobs": 4}}
        speed = {"Slow": {"core": 2, "start_s": 0.5, "mb_s": 0.5}, "Fast": {"core": 10, "start_s": 0, "mb_s": 1000}}
        old, batch.speeds = batch.speeds, lambda: speed
        try:
            choose = lambda count, work, size=0: batch.rank(list(machines), machines, {"kind": "linux", "cpus": 1, "work": work, "bytes": size}, count)  # noqa: E731
            self.assertEqual(choose(4, 10), ["Fast"])                   # the fast one is done before the slow one's first task
            self.assertEqual(choose(40, 10), ["Fast", "Slow"])          # enough work for both
            self.assertEqual(choose(40, 10, 60_000_000), ["Fast"])      # 60 MB over a slow connection is not worth it
        finally:
            batch.speeds = old

    def test_trial_and_off_machines(self):
        self.hosts(Guest={**LINUX, "mode": "trial", "wall_s": 60}, Away={**LINUX, "mode": "off"})
        for args in (["--", "true"], ["--on", "Away", "--", "true"], ["--on", "Guest", "--time", 61, "--", "true"], ["--on", "Nobody", "--", "true"]):
            self.assertEqual(self.batch("submit", *args)[0], 2, args)

    def test_wrong_usage_is_said_plainly(self):
        for args, words in ((["submit"], "what should run"), (["submit", "--file", "/no/such", "--time", 5, "--", "true"], "no such file"),
                            (["status", 99], "no job 99"), (["submit", "--array", "5-1", "--", "true"], "1 to 10000")):
            code, text = self.batch(*args)
            self.assertEqual(code, 2)
            self.assertIn(words, text)


if __name__ == "__main__":
    unittest.main()
