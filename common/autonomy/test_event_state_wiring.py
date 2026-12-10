"""NA-13/14 (Gwyn 2026-12-10): the harness marks the durable event store truthfully.
Real EventStore + real Harness, ranker and chunker; fake Aigel and adapter."""

from pathlib import Path
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import autonomyd  # noqa: E402
import events  # noqa: E402
import sense  # noqa: E402
from test_harness import CAT, DOG, HarnessTest  # noqa: E402

EMPTY_FRAME = sense.format_line(5, "camera", "frame.analyzed", {"objects": "0"}, "nothing seen")


class Store(unittest.TestCase):
    def setUp(self):
        self.s = events.EventStore(str(Path(tempfile.mkdtemp()) / "e.db"), noob_name="t", boot_id="b")

    def test_identical_lines_map_to_distinct_events_and_delivered_leave_lookup(self):
        a, b = self.s.capture("x", "t"), self.s.capture("x", "t")
        ids = self.s.captured_ids_for(["x", "x", "missing"], 0)
        self.assertEqual(ids, [a.event_id, b.event_id])
        self.s.mark_delivered([a.event_id], "m1")
        self.assertEqual(self.s.captured_ids_for(["x"], 0), [b.event_id])

    def test_lookback_window(self):
        self.s.capture("x", "t")
        self.assertEqual(self.s.captured_ids_for(["x"], time.time() + 10), [])

    def test_ignore_raw_marks_newest_with_reason(self):
        self.s.capture("y", "t")
        newest = self.s.capture("y", "t")
        self.assertEqual(self.s.ignore_raw("y", "camera_no_objects", 0), newest.event_id)
        self.assertEqual(self.s.count_by_state(), {"captured": 1, "ignored": 1})
        self.assertIsNone(self.s.ignore_raw("nope", "r", 0))


class Wiring(HarnessTest):
    def setUp(self):
        super().setUp()
        self.store = events.EventStore(str(Path(tempfile.mkdtemp()) / "e.db"), noob_name="t", boot_id="b")
        self.hooks = autonomyd._EventHooks(self.store, self.logs.append)

    def feed(self, line):
        self.store.capture(line, "lynx")
        self.inbox.append(line)

    def test_delivered_message_carries_ids_and_marks_them(self):
        h = self.make(event_hooks=self.hooks)
        self.feed(CAT)
        h.step()
        msg = self.adapter.messages[0]
        self.assertEqual(len(msg["event_ids"]), 1)
        self.assertEqual(self.store.count_by_state(), {"delivered": 1})
        self.store.ack(msg["event_ids"])          # what the worker does when the job ends
        self.assertEqual(self.store.count_by_state(), {"acked": 1})

    def test_refused_delivery_keeps_events_captured_then_retry_marks_them(self):
        h = self.make(event_hooks=self.hooks)
        busy = {"on": True}
        real = self.adapter.deliver
        self.adapter.deliver = lambda m: {"status": "busy", "id": m["id"], "detail": ""} if busy["on"] else real(m)
        self.feed(CAT)
        h.step()
        self.assertEqual(self.store.count_by_state(), {"captured": 1})
        busy["on"] = False
        self.clock.t += 5
        h.step()
        self.assertEqual(self.store.count_by_state(), {"delivered": 1})
        self.assertEqual(len(self.adapter.messages[-1]["event_ids"]), 1)

    def test_null_perception_drop_is_recorded_as_ignored(self):
        h = self.make(event_hooks=self.hooks)
        self.feed(EMPTY_FRAME)
        h.step()
        self.assertEqual(self.store.count_by_state(), {"ignored": 1})
        self.assertEqual(self.adapter.messages, [])

    def test_store_errors_never_stop_delivery(self):
        class Broken:
            def ignored(self, *a): raise RuntimeError("db locked")
            def ids_for(self, *a): raise RuntimeError("db locked")
            def delivered(self, *a): raise RuntimeError("db locked")
        h = self.make(event_hooks=Broken())
        self.inbox += [CAT, EMPTY_FRAME]
        h.step()
        self.assertEqual([m["text"] for m in self.adapter.messages], ["A cat appeared in front of you"])
        self.assertNotIn("event_ids", self.adapter.messages[0])
        self.assertTrue(any("event lookup failed" in l for l in self.logs))

    def test_without_hooks_messages_are_unchanged(self):
        h = self.make()
        self.inbox.append(CAT)
        h.step()
        self.assertNotIn("event_ids", self.adapter.messages[0])


# Keep the imported HarnessTest's own tests from running twice in this file.
del HarnessTest

if __name__ == "__main__":
    unittest.main()
