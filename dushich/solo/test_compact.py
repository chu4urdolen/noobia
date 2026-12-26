"""Offline checks for Solo's opt-in context gate; never touches a live TUI."""

import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from contextlib import redirect_stdout


SPEC = importlib.util.spec_from_file_location("solo_compact", Path(__file__).with_name("compact.py"))
compact = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(compact)


class CompactTest(unittest.TestCase):
    def test_prepare_shows_checkpoint_and_hashes_without_tui_input(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            source = state / "rollout.jsonl"
            source.write_text("{}\n")
            handoff = state / "handoff.txt"
            handoff.write_text("Active task: finish review\nKey hashes: ae82000c\nOpen gates and owners: none")
            args = type("Args", (), {"checkpoint": "iris:77", "summary_file": str(handoff),
                "no_open_handoffs": True, "no_pending_verdicts": True, "ignore_untracked": []})()
            output = io.StringIO()
            with (mock.patch.object(compact, "STATE", state),
                  mock.patch.object(compact, "checkpoint", return_value={"label": "iris:77", "text": "At ae82000c"}),
                  mock.patch.object(compact, "git_blockers", return_value=[]),
                  mock.patch.object(compact, "lock_blockers", return_value=[]),
                  mock.patch.object(compact, "transcript", return_value=source),
                  mock.patch.object(compact.subprocess, "Popen") as launch,
                  redirect_stdout(output)):
                self.assertEqual(compact.prepare(args), 0)
            self.assertIn("checkpoint iris:77", output.getvalue())
            self.assertIn("ae82000c", output.getvalue())
            self.assertIn("type /compact yourself", output.getvalue())
            self.assertEqual(launch.call_count, 1)

    def test_summary_is_bounded_and_structured(self):
        good = "Active task: fix one thing\nKey hashes: ae82000c\nOpen gates and owners: none"
        self.assertEqual(compact.summary(good), good)
        with self.assertRaises(ValueError):
            compact.summary("Active task: vague")
        with self.assertRaises(ValueError):
            compact.summary(good + "x" * 4000)

    def test_checkpoint_must_be_recent_and_dushich_authored(self):
        row = {"id": 12, "author": "Dushich", "note": "Checkpoint ae82000c",
               "created_at": compact.datetime.now(compact.timezone.utc).isoformat()}
        with mock.patch.object(compact, "command", side_effect=lambda *unused: json.dumps([row])):
            self.assertEqual(compact.checkpoint("iris:12")["label"], "iris:12")
            with self.assertRaises(ValueError):
                compact.checkpoint("iris:13")
            row["author"] = "Aria"
            with self.assertRaises(ValueError):
                compact.checkpoint("iris:12")

    def test_journal_checkpoint_uses_exact_entry(self):
        day = compact.datetime.now(compact.timezone.utc).date().isoformat()
        with mock.patch.object(compact, "command", return_value=json.dumps([
            {"id": 8, "day": day, "text": "My checkpoint"}])):
            self.assertEqual(compact.checkpoint(f"journal:{day}:8")["text"], "My checkpoint")
            with self.assertRaises(ValueError):
                compact.checkpoint(f"journal:{day}:9")

    def test_git_blocks_uncommitted_except_exact_named_untracked(self):
        data = " M common/x.py\0?? iris/.BACKLOG.md.swp\0"
        with mock.patch.object(compact, "command", return_value=data):
            self.assertEqual(compact.git_blockers({"iris/.BACKLOG.md.swp"}), ["common/x.py"])
            self.assertEqual(len(compact.git_blockers(set())), 2)

    def test_lock_blockers_tolerates_empty_listing(self):
        with mock.patch.object(compact, "command", return_value='"no locks held"'):
            self.assertEqual(compact.lock_blockers(), [])
        with mock.patch.object(compact, "command", return_value=json.dumps([
                {"path": "/noobia/x", "holder": "dushich"},
                {"path": "/noobia/y", "holder": "Aria"}])):
            self.assertEqual(compact.lock_blockers(), ["/noobia/x"])

    def test_reprepare_supersedes_old_receipt(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            with mock.patch.object(compact, "STATE", state):
                compact.save(state / "old.json", {"status": "armed", "transcript": "/tmp/a"})
                compact.save(state / "other.json", {"status": "armed", "transcript": "/tmp/b"})
                compact.supersede_existing(Path("/tmp/a"))
                self.assertEqual(json.loads((state / "old.json").read_text())["status"], "superseded")
                self.assertEqual(json.loads((state / "other.json").read_text())["status"], "armed")

    def test_watch_logs_only_after_turn_complete_and_compacted(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            transcript = state / "rollout.jsonl"
            transcript.write_text("\n".join(json.dumps(item) for item in [
                {"type": "compacted", "timestamp": "first"},
                {"type": "event_msg", "payload": {"type": "task_complete"}},
                {"type": "compacted", "timestamp": "second"},
            ]) + "\n")
            token = "123456789abc"
            with mock.patch.object(compact, "STATE", state):
                compact.save(state / f"{token}.json", {
                    "id": token, "status": "armed", "checkpoint": {"label": "iris:123"},
                    "transcript": str(transcript), "offset": 0,
                })
                with mock.patch.object(compact, "command", return_value="") as called:
                    self.assertEqual(compact.watch(token), 0)
                self.assertEqual(called.call_count, 1)
                receipt = json.loads((state / f"{token}.json").read_text())
                self.assertEqual(receipt["status"], "compacted")
                self.assertEqual(receipt["compacted_at"], "second")


if __name__ == "__main__":
    unittest.main()
