#!/usr/bin/env python3
import unittest
from common.autonomy import trigger, sense


class TestTriggerSumPriority(unittest.TestCase):
    def L(self, p, s="test", e="ev", text=""):
        return sense.format_line(p, s, e, text=text)

    def test_p20_triggers_immediately(self):
        c = trigger.Chunker(priority_mode="sum", priority_threshold=20)
        c.feed(self.L(0, text="sample"), 0.0)
        closed = c.feed(self.L(20, text="urgent"), 1.0)
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["reason"], "priority")
        self.assertEqual(len(closed[0]["lines"]), 2)

    def test_multiple_p4_events_trigger_at_sum_20(self):
        c = trigger.Chunker(priority_mode="sum", priority_threshold=20)
        for i in range(4):
            res = c.feed(self.L(4, e=f"tap{i}"), float(i))
            self.assertEqual(res, [])
        # 5th event brings sum to 20
        res = c.feed(self.L(4, e="tap4"), 4.0)
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["reason"], "priority")
        self.assertEqual(len(res[0]["lines"]), 5)

    def test_busy_accumulates_and_flushes_when_unbusy(self):
        busy_flag = True
        c = trigger.Chunker(priority_mode="sum", priority_threshold=20, is_busy=lambda: busy_flag)
        # Feed P20 while busy: should not close early
        res = c.feed(self.L(20, text="urgent"), 1.0)
        self.assertEqual(res, [])
        # Free busy flag and tick
        busy_flag = False
        closed = c.tick(2.0)
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["reason"], "priority")

    def test_snapshot_restore_preserves_buffered_events(self):
        c1 = trigger.Chunker(priority_mode="sum", priority_threshold=20, is_busy=lambda: True)
        c1.feed(self.L(20, s="hearing", e="speech", text="Hello Lynx"), 10.0)
        snap = c1.snapshot()

        c2 = trigger.Chunker(priority_mode="sum", priority_threshold=20, is_busy=lambda: False)
        c2.restore(snap)
        closed = c2.tick(12.0)
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["lines"][0]["text"], "Hello Lynx")

    def test_harness_retries_failed_delivery_never_drops(self):
        from common.autonomy import harness
        class FlakyAdapter:
            def __init__(self):
                self.busy = True
                self.delivered = []
            def is_busy(self):
                return self.busy
            def deliver(self, msg):
                if self.busy:
                    return {"status": "failed", "detail": "AgentBusy"}
                self.delivered.append(msg["text"])
                return {"status": "delivered"}

        adapter = FlakyAdapter()
        now = [100.0]
        h = harness.Harness(
            host="lynx", read_new=lambda: [],
            chunker=trigger.Chunker(priority_mode="sum", priority_threshold=20),
            client=None, adapter=adapter, ranker=None, emit=lambda l: None,
            log=lambda s: None, clock=lambda: now[0], aigel_enabled=False,
        )
        # First delivery fails with AgentBusy -> queued, not dropped
        self.assertEqual(h._deliver("ranker", "You heard: run air capture.", [], "hearing-speech"), 0)
        self.assertEqual(len(h.pending_deliveries), 1)
        self.assertEqual(h.dropped, 0)

        # Next step while still busy -> still held
        now[0] = 105.0
        h.step()
        self.assertEqual(len(h.pending_deliveries), 1)
        self.assertEqual(adapter.delivered, [])

        # Worker frees up -> delivered cleanly
        adapter.busy = False
        now[0] = 110.0
        res = h.step()
        self.assertEqual(res["delivered"], 1)
        self.assertEqual(len(h.pending_deliveries), 0)
        self.assertEqual(adapter.delivered, ["You heard: run air capture."])

    def test_harness_concatenates_multiple_pending_post_regex_deliveries(self):
        from common.autonomy import harness
        class FlakyAdapter:
            def __init__(self):
                self.busy = True
                self.delivered = []
            def is_busy(self):
                return self.busy
            def deliver(self, msg):
                if self.busy:
                    return {"status": "failed", "detail": "AgentBusy"}
                self.delivered.append(msg["text"])
                return {"status": "delivered"}

        adapter = FlakyAdapter()
        now = [100.0]
        h = harness.Harness(
            host="lynx", read_new=lambda: [],
            chunker=trigger.Chunker(priority_mode="sum", priority_threshold=20),
            client=None, adapter=adapter, ranker=None, emit=lambda l: None,
            log=lambda s: None, clock=lambda: now[0], aigel_enabled=False, combine=True,
        )
        # Two separate post-regex observations arrive while busy
        h._deliver("ranker", "Someone pressed and held your screen.", ["raw1"], "touch-hold")
        h._deliver("ranker", "You heard someone say: run air capture.", ["raw2"], "hearing-speech")
        self.assertEqual(len(h.pending_deliveries), 2)

        # Worker frees up -> delivered as ONE concatenated observation
        adapter.busy = False
        now[0] = 110.0
        res = h.step()
        self.assertEqual(res["delivered"], 1)
        self.assertEqual(len(h.pending_deliveries), 0)
        self.assertEqual(adapter.delivered, [
            "Someone pressed and held your screen. You heard someone say: run air capture."
        ])


if __name__ == "__main__":
    unittest.main()
