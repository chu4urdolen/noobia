"""Offline tests for dushich-status: synthetic process tables and `ss` text, no /proc or Ollama."""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import status

CODEX = "/noobia/common/runtime/codex/node_modules/.bin/codex"
MIND = [CODEX, "--oss", "--local-provider", "ollama", "--model", "qwen3.8:27b", "exec", "--json", "-"]
SOLO = [CODEX, "--oss", "--local-provider", "ollama", "--model", "qwen3.8:27b"]
UP = {"up": True, "loaded": True}


def table(*rows):
    """rows: (pid, ppid, start, argv)"""
    return {pid: {"ppid": ppid, "start": start, "argv": argv} for pid, ppid, start, argv in rows}


def server_socket(port, received, sent, lastsnd, lastrcv):
    """One Ollama-side `ss -tinH` record."""
    extra = f" bytes_sent:{sent} bytes_acked:{sent + 1}" if sent else ""
    return (f"0      0      127.0.0.1:11434 127.0.0.1:{port}\n"
            f"\t bbr wscale:10,10 rto:200 rtt:0.02/0.01 mss:32768 cwnd:10{extra} bytes_received:{received}"
            f" segs_out:8 segs_in:13 lastsnd:{lastsnd} lastrcv:{lastrcv} lastack:{lastrcv} minrtt:0.02\n")


def client_socket(port, pid, name="python3"):
    return f'0      0      127.0.0.1:{port} 127.0.0.1:11434 users:(("{name}",pid={pid},fd=4))\n'


PROCS = table(
    (10, 1, 1, ["claude"]), (11, 10, 2, ["python3", "/noobia/common/dushich/mcp.py", "--agent", "gwyn"]),
    (12, 10, 50, ["bash", "-c", "dushich exec ..."]), (13, 12, 51, MIND),
    (20, 1, 3, ["python3", "/noobia/common/dushich/helper_banshee.py", "watch"]), (21, 20, 40, MIND),
    (30, 1, 4, ["python3", "/noobia/common/dushich/bridge.py", "--agent", "banshee", "_worker", "R"]),
    (31, 30, 5, ["bash", "/noobia/dushich/coding/dushich-launcher", "exec"]), (32, 31, 60, MIND),
    (40, 1, 6, ["python3", "/noobia/common/tools/dushich_explore.py", "_worker", "J"]), (41, 40, 70, MIND),
    (50, 1, 7, ["/usr/bin/python3", "/noobia/aria/dushich-bridge", "ask"]), (51, 50, 80, MIND),
    (60, 1, 8, ["/usr/bin/python3", "/noobia/common/dushich/helper_mirror.py", "watch"]),
    (61, 60, 90, ["python3", "/noobia/dushich/coding/dushich_summarizer.py", "--file", "x"]),
    (70, 1, 9, ["/usr/bin/python3", "/noobia/aria/inference/ollama-proxy.py"]),
    (80, 1, 10, ["tmux"]), (81, 80, 11, SOLO),
)


class AttributionTest(unittest.TestCase):
    def test_every_route_is_attributed_the_same_way(self):
        clis = status.agent_clis(PROCS)
        got = {pid: status.attribute(pid, PROCS, clis) for pid in (13, 21, 32, 41, 51, 60, 61, 70, 81)}
        self.assertEqual(got, {13: ("gwyn", "exec"), 21: ("banshee", "mirror"), 32: ("banshee", "task"),
                               41: ("", "explore"), 51: ("aria", "ask"), 60: ("aria", "mirror"),
                               61: ("aria", "mirror"), 70: ("lan", "lan"), 81: ("dushich", "solo")})

    def test_jobs_skip_nested_minds_and_interactive_solo(self):
        procs = table(
            (5, 1, 1, ["python3", "/noobia/common/dushich/helper_gwyn.py", "ask"]), (6, 5, 2, MIND),
            (7, 6, 3, ["bash", "-c", "dushich-summarizer --file y"]),
            (8, 7, 4, ["python3", "/noobia/dushich/coding/dushich_summarizer.py", "--file", "y"]),
            (9, 1, 5, SOLO))
        self.assertEqual([(j["pid"], j["agent"], j["kind"]) for j in status.jobs(procs)], [(6, "gwyn", "ask")])

    def test_read_processes_reads_this_process(self):
        procs = status.read_processes()
        self.assertEqual(procs[os.getpid()]["ppid"], os.getppid())


class SocketTest(unittest.TestCase):
    def test_waiting_answering_and_idle(self):
        server = (server_socket(1001, 377098, 0, 9838, 9838)        # request in, nothing sent: waiting
                  + server_socket(1002, 5000, 900, 120, 40000)       # streaming now: answering
                  + server_socket(1003, 5000, 900, 50000, 60000)     # reply done long ago: idle
                  + server_socket(1004, 7000, 900, 30000, 2000)      # new request on keep-alive: waiting
                  + server_socket(1005, 0, 0, 100, 100))             # nothing received: idle
        client = client_socket(1001, 60) + client_socket(1002, 21, "codex") + client_socket(1004, 70)
        found = {r["port"]: (r["pid"], r["state"], r["waited_ms"]) for r in status.parse_sockets(server, client)}
        self.assertEqual(found, {1001: (60, "waiting", 9838), 1002: (21, "answering", 40000),
                                 1004: (70, "waiting", 2000)})

    def test_line_puts_the_answer_first_then_longest_wait(self):
        line = status.ollama_line([{"state": "waiting", "waited_ms": 5}, {"state": "waiting", "waited_ms": 90},
                                   {"state": "answering", "waited_ms": 1}])
        self.assertEqual([(r["state"], r["waited_ms"]) for r in line],
                         [("answering", 1), ("waiting", 90), ("waiting", 5)])

    def test_real_ss_runs(self):
        server, client = status.read_sockets()
        self.assertIsInstance(status.parse_sockets(server, client), list)


class StateTest(unittest.TestCase):
    line = [{"agent": "banshee", "kind": "mirror"}, {"agent": "lan", "kind": "lan"},
            {"agent": "gwyn", "kind": "task"}]

    def s(self, agent, line=None, live=(), ollama=UP, blocked=False):
        return status.agent_state(agent, self.line if line is None else line, list(live), ollama, blocked)

    def test_states(self):
        self.assertEqual(self.s("banshee")["text"], "Dushich: reading")
        self.assertEqual(self.s("gwyn")["text"], "Dushich: queued #3")
        self.assertEqual(self.s("Aria")["text"], "Dushich: with Banshee")
        self.assertEqual(self.s("aria", line=[{"agent": "", "kind": "other"}])["text"], "Dushich: with others")
        self.assertEqual(self.s("aria", line=[])["text"], "Dushich: idle")
        self.assertEqual(self.s("aria", line=[], blocked=True)["text"], "Dushich: needs Aria")
        self.assertEqual(self.s("aria", line=[], live=[{"agent": "aria", "kind": "task"}])["text"], "Dushich: task")
        self.assertEqual(self.s("banshee", ollama={"up": True, "loaded": False})["state"], "loading")
        self.assertEqual(self.s("gwyn", ollama={"up": False, "loaded": False})["text"], "Dushich: offline")

    def test_old_idle_job_never_queues_anyone(self):
        """The 'stuck queued #2' bug: an older live job no longer puts others in line."""
        live = [{"agent": "aria", "kind": "mirror", "start": 1}, {"agent": "banshee", "kind": "mirror", "start": 2}]
        self.assertEqual(self.s("banshee", line=[{"agent": "banshee", "kind": "mirror"}], live=live)["text"],
                         "Dushich: reading")

    def test_gpu_summary_and_text_widths(self):
        self.assertEqual(status.ollama_summary(self.line, UP)["text"], "GPU: busy +2 queued")
        self.assertEqual(status.ollama_summary([], UP)["text"], "GPU: idle")
        texts = [self.s("banshee", line=[{"agent": "banshee", "kind": k}])["text"] for k in status.LABELS]
        texts += ["Dushich: needs Banshee", "Dushich: with Banshee", "Dushich: with others", "Dushich: queued #10", "GPU: busy +10 queued"]
        self.assertLessEqual(max(map(len, texts)), 22, texts)


class BlockedHandoffTest(unittest.TestCase):
    def test_recent_needs_review_only(self):
        with tempfile.TemporaryDirectory() as folder:
            status.NOOBIA = Path(folder)
            runs = Path(folder) / "gwyn-app-nub/private/task-runs"
            now = datetime(2026, 11, 26, 18, 0, tzinfo=timezone.utc)
            self.assertFalse(status.blocked_handoff("gwyn", now=now))
            run = runs / "20261126T170000Z-0123abcd"
            run.mkdir(parents=True)
            state = {"status": "needs_gwyn", "finished": (now - timedelta(hours=1)).isoformat()}
            (run / "state.json").write_text(json.dumps(state))
            self.assertTrue(status.blocked_handoff("gwyn", now=now))
            self.assertFalse(status.blocked_handoff("gwyn", now=now + timedelta(hours=12)))
            state["status"] = "done"
            (run / "state.json").write_text(json.dumps(state))
            self.assertFalse(status.blocked_handoff("gwyn", now=now))


if __name__ == "__main__":
    unittest.main()
