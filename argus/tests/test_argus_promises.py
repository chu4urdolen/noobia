import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / "tools/argus_promises.py"


def run_open(root):
    """Run `argus_promises.py open` against a promises root and return the listed promise ids."""
    env = {"PROMISES_ROOT": root, "PATH": __import__("os").environ.get("PATH", "")}
    out = subprocess.run([sys.executable, str(TOOL), "open"], text=True, capture_output=True,
                         env=env, timeout=20)
    return sorted(json.loads(line)["promise_id"]
                  for line in out.stdout.splitlines() if line.strip())


def write_ledger(root, records):
    year = Path(root) / "2026"
    year.mkdir(parents=True, exist_ok=True)
    (year / "2026-12.jsonl").write_text("\n".join(json.dumps(r) for r in records) + "\n")


def promise(pid):
    return {"record": "promise", "promise_id": pid, "promisee": ["gwyn"],
            "promised_at": "2026-12-21", "what": pid}


def step(pid, i, status):
    return {"record": "step", "promise_id": pid, "recorded_at": f"2026-12-21T10:0{i}:00Z",
            "status": status}


class OpenListStanding(unittest.TestCase):
    """A 'corrected' step fixes an earlier step's record; it is not a standing, so
    readers skip it when finding the standing (see PROMISES-LEDGER.md)."""

    def _open_ids(self, records):
        with tempfile.TemporaryDirectory() as root:
            write_ledger(root, records)
            return run_open(root)

    def test_corrected_step_on_open_promise_stays_open(self):
        # A was open, then a corrected step fixed its provenance; it must still list as open.
        self.assertEqual(
            self._open_ids([promise("A"), step("A", 0, "open"), step("A", 1, "corrected")]),
            ["A"])

    def test_corrected_step_on_kept_promise_does_not_open(self):
        # B was kept, then a corrected step fixed its provenance; it must NOT list as open.
        self.assertEqual(
            self._open_ids([promise("B"), step("B", 0, "kept"), step("B", 1, "corrected")]),
            [])

    def test_promise_with_only_a_corrected_step_stays_open(self):
        # C has no real step yet, only a corrected one; it stands as open (no standing set).
        self.assertEqual(
            self._open_ids([promise("C"), step("C", 0, "corrected")]),
            ["C"])

    def test_real_standings_still_decide(self):
        # No step -> open; open -> open; kept -> not open; reopened -> open; kept-after -> not open.
        self.assertEqual(self._open_ids([
            promise("D"),                        # no step
            promise("E"), step("E", 0, "open"),
            promise("F"), step("F", 0, "kept"),
            promise("G"), step("G", 0, "partly_kept"),
            promise("H"), step("H", 0, "kept"), step("H", 1, "open"),
            promise("I"), step("I", 0, "open"), step("I", 1, "kept"),
        ]), ["D", "E", "H"])


if __name__ == "__main__":
    unittest.main()
