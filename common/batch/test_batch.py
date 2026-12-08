"""Tests for noobia-batch: real jobs in the real sandbox on this machine, with a state folder of their own."""

import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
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

    def schedulers(self):
        mine = []
        for pid in subprocess.run(["pgrep", "-f", "batch.py schedule"], capture_output=True, text=True).stdout.split():
            try:
                if f"NOOBIA_BATCH_STATE={self.top}/state".encode() in Path(f"/proc/{pid}/environ").read_bytes():
                    mine.append(int(pid))
            except OSError:
                pass
        return mine

    def end_everything(self):
        for job in json.loads(self.batch("status", "--json")[1])["jobs"]:
            self.batch("cancel", job["job"])
        self.until(lambda: not self.schedulers(), 25)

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
        return json.loads(self.batch("result", job, "--json")[1])["results"]

    def task(self, job):
        return json.loads(self.batch("status", job, "--json")[1])["tasks"][0]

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

    def test_isolation(self):
        result = self.finish(self.submit("--file", HERE / "programs/isolation_check.py", "--", "python3", "isolation_check.py"))[0]
        self.assertEqual(result["state"], "done", result["stdout"])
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
        job = self.submit("--", "sleep", "4321")
        alive = lambda: subprocess.run(["pgrep", "-fx", "sleep 4321"], capture_output=True).returncode == 0  # noqa: E731
        self.until(alive)
        self.batch("cancel", job)
        self.until(lambda: not alive())
        self.assertEqual(self.task(job)["state"], "cancelled")

    def test_killed_scheduler_leaves_nothing_and_the_job_still_finishes(self):
        job = self.submit("--", "sleep", "3.21")
        self.until(lambda: self.task(job)["state"] == "running")
        mine = self.schedulers()
        for pid in mine:
            os.kill(pid, signal.SIGKILL)
        self.assertTrue(mine)
        self.assertEqual(self.finish(job)[0]["state"], "done")   # wait starts a new scheduler

    def test_switch_on_the_machine_wins(self):
        job = self.submit("--", "sleep", "5")
        self.until(lambda: self.task(job)["state"] == "running")
        switch = self.top / ".config/noobia/batch-off"
        switch.parent.mkdir(parents=True)
        switch.touch()
        self.until(lambda: self.task(job)["state"] == "waiting")
        self.assertIn("switched off", self.task(job)["why"])
        self.assertEqual(self.task(job)["tries"], 0)
        self.batch("cancel", job)

    def test_hot_or_unreadable_machine_gets_nothing(self):
        self.hosts(Here={**LINUX, "pause_c": 1})
        job = self.submit("--", "true")
        self.until(lambda: self.task(job)["why"])
        self.assertRegex(self.task(job)["why"], r"chip at \d+ C|no CPU temperature")
        self.batch("cancel", job)

    def test_machine_that_vanishes_is_tried_three_times(self):
        self.hosts(Gone={**LINUX, "connect": "ssh:no-such-noob.invalid"})
        result = self.finish(self.submit("--", "true"))[0]
        self.assertEqual((result["state"], result["tries"]), ("failed", 3))

    def test_heat_pauses_and_the_clock_limit_counts_pauses(self):
        heat = self.top / "heat"
        source = (HERE / "runner.py").read_text()
        source = source.replace("\nmain()\n", f"\ndef chip_c():\n    t = read({str(heat)!r})\n    return float(t) if t else None\n\nmain()\n")

        def start(wall):
            heat.write_text("40")
            empty = io.BytesIO()
            tarfile.open(fileobj=empty, mode="w").close()
            ask = {"command": ["sleep", "2"], "env": {}, "cores": 1, "mem_mb": 200, "seconds": 10, "wall_s": wall, "pause_c": 70, "tar_bytes": len(empty.getvalue())}
            process = subprocess.Popen([sys.executable, "-I", "-c", source], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=self.env)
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
        process = start(3)
        heat.write_text("90")   # stays hot
        self.assertIn("on the clock", result(process)["stopped"])


class Choosing(Case):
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
