#!/usr/bin/env python3
"""forge-presence: keep a steady, debounced record of which conversation each Noob has open.

Local Forge agents are probed every LOCAL_S seconds; Lynx and Argus (over SSH) every
REMOTE_S seconds in their own thread, so a slow phone never delays the Forge.

Steadiness rules:
- a *new* conversation ID is committed only after it is seen in CONFIRM consecutive probes;
- a conversation is dropped (no conversation / offline) only after it has been missing for
  DROP_LOCAL_S (local) or DROP_REMOTE_S (remote) seconds, so a restart blip or one lost SSH
  probe does not flap the record; until then the row is marked "stale": true;
- a failing detector never kills the loop; its error is shown on the row.

Writes ~/.local/state/noobia/forge-presence.json atomically every cycle (with a heartbeat),
and every committed change into forge-talk.db (presence_changes). Runs as the user unit
noobia-forge-presence.service.
"""

from __future__ import annotations

import json
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forge_talk as ft  # noqa: E402
import live_contacts  # noqa: E402

LOCAL_S = 1.5
REMOTE_S = 20.0
CONFIRM = 2
DROP_LOCAL_S = 6.0
DROP_REMOTE_S = 75.0
RESUME_MAX_AGE_S = 120.0


# Syra has a boot, even when Rose has chosen no conversation. Keep machines
# outside ft.NOOBS. Her outgoing mailbox is separate from an open chat.
def syra_presence() -> dict:
    try:
        run = subprocess.run(ft.syra_ssh("cat /proc/sys/kernel/random/boot_id && "
                                         f"if test -f {ft.SYRA_PUT}; then echo inbox; fi"),
                             capture_output=True, text=True, timeout=8, check=True)
        boot, *flags = run.stdout.strip().splitlines()
        return {"online": True, "boot_id": str(uuid.UUID(boot)), "checked_at": time.time(),
                "inbox": flags == ["inbox"]}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"online": None, "checked_at": time.time()}


class Steady:
    """Debounce one Noob's detections into a committed record."""

    def __init__(self, drop_after: float, confirm: int = CONFIRM):
        self.drop_after, self.confirm = drop_after, confirm
        self.committed: dict | None = None
        self.since: str | None = None
        self.candidate, self.count = None, 0
        self.missing_since: float | None = None

    def feed(self, found: dict, now: float) -> tuple[dict, tuple | None]:
        """Returns (row to publish, change or None); change = (old_id, new_id)."""
        cid = found.get("conversation_id")
        old = (self.committed or {}).get("conversation_id")
        change = None
        if cid:
            self.missing_since = None
            if cid == old:
                self.candidate, self.count = None, 0
                self.committed = found
            else:
                self.count = self.count + 1 if cid == self.candidate else 1
                self.candidate = cid
                if self.count >= self.confirm:
                    self.committed, self.since = found, ft.now_iso()
                    self.candidate, self.count = None, 0
                    change = (old, cid)
        else:
            self.candidate, self.count = None, 0
            if old:
                self.missing_since = self.missing_since or now
                if now - self.missing_since >= self.drop_after:
                    self.committed, self.since, self.missing_since = found, ft.now_iso(), None
                    change = (old, None)
            else:
                if self.committed is None or self.committed.get("online") != found.get("online"):
                    self.since = ft.now_iso()
                self.committed = found
        row = dict(self.committed or found)
        if self.committed is None:          # first sightings, not yet confirmed
            row = {**found, "conversation_id": None, "detail": "confirming: " + found.get("detail", "")}
        row["since"] = self.since
        row["stale"] = bool(self.missing_since)
        if row["stale"]:
            row["latest_probe"] = found.get("detail") or found.get("error")
        return row, change


class Service:
    def __init__(self):
        self.rows: dict[str, dict] = {}
        self.machines: dict[str, dict] = {}
        self.steady = {n.key: Steady(DROP_REMOTE_S if n.remote else DROP_LOCAL_S, 1 if n.remote else CONFIRM)
                       for n in ft.NOOBS.values()}
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.contacts: dict | None = None
        self.resume(ft.read_presence(max_age=RESUME_MAX_AGE_S))

    def resume(self, previous: dict | None) -> None:
        """After a restart, start from the last record (if recent) so nothing flaps or loses `since`."""
        for key, row in ((previous or {}).get("noobs") or {}).items():
            if key in self.steady and row.get("conversation_id"):
                self.steady[key].committed, self.steady[key].since = row, row.get("since")
                self.rows[key] = row

    def observe(self, noob: ft.Noob) -> None:
        found = ft.detect(noob)
        with self.lock:
            row, change = self.steady[noob.key].feed(found, time.time())
            self.rows[noob.key] = row
        if change:
            try:
                with ft.db() as conn:
                    conn.execute("INSERT INTO presence_changes (at, noob, old_conversation, new_conversation, detail)"
                                 " VALUES (?,?,?,?,?)", (ft.now_iso(), noob.name, change[0], change[1], row.get("detail")))
            except Exception as exc:
                print(f"could not record change: {exc}", file=sys.stderr, flush=True)
            print(f"{noob.name}: {change[0] or '-'} -> {change[1] or '-'} ({row.get('detail')})", flush=True)

    def current(self, noob: ft.Noob) -> dict:
        """A waiting message goes to the conversation open now: local terminals re-detected live."""
        if noob.remote:
            with self.lock:
                return dict(self.rows.get(noob.key) or {})
        return ft.detect(noob)

    def publish(self) -> None:
        with self.lock:
            data = {"heartbeat": time.time(), "updated_at": ft.now_iso(),
                    "noobs": {k: self.rows[k] for k in ft.NOOBS if k in self.rows}, "contacts": self.contacts,
                    "machines": dict(self.machines)}
        ft.write_atomic(ft.PRESENCE_FILE, json.dumps(data, indent=1))

    def remote_loop(self) -> None:
        while not self.stop.is_set():
            try:
                ft.keep_iris_link()
            except Exception as exc:
                print(f"Iris link: {exc}", file=sys.stderr, flush=True)
            for noob in ft.NOOBS.values():
                if noob.remote and not self.stop.is_set():
                    self.observe(noob)
            try:
                syra = self.machines.get("syra")
                if not syra or time.time() - syra["checked_at"] >= 60:
                    syra = syra_presence()
                with self.lock:
                    self.machines["syra"] = syra
                    rows = dict(self.rows)
                book = live_contacts.build(rows, here="Nexus", syra=syra)
                with self.lock:
                    self.contacts = book
            except Exception as exc:
                print(f"live contact book: {exc}", file=sys.stderr, flush=True)
            for noob in ft.NOOBS.values():
                if noob.remote and not self.stop.is_set():
                    self.outbox(noob)
            if not self.stop.is_set():
                self.outbox(ft.ROSE_OUTBOX)
            self.stop.wait(REMOTE_S)

    def outbox(self, noob: ft.Noob) -> None:
        """Collect outgoing mail while the sending machine is reachable."""
        with self.lock:
            rows = dict(self.rows)
            machine = self.machines.get("syra") if noob == ft.ROSE_OUTBOX else rows.get(noob.key)
        if not (machine or {}).get("online"):
            return
        try:
            for result in ft.collect_outbox(noob, rows, contacts=self.contacts):
                print(f"{noob.name} outbox {result['id']}: {result.get('status')} -> {result.get('to')}", flush=True)
        except Exception as exc:
            print(f"{noob.name} outbox: {exc}", file=sys.stderr, flush=True)
        if noob == ft.ROSE_OUTBOX and machine.get("inbox"):
            try:
                ft.deliver_syra_mail()
            except Exception as exc:
                print(f"Syra inbox: {type(exc).__name__}", file=sys.stderr, flush=True)
        if noob.key in ("iris", "lynx"):
            try:
                for msg_id in ft.collect_replies(noob.name):
                    print(f"{noob.name} answered #{msg_id}", flush=True)
            except Exception as exc:
                print(f"{noob.name}'s replies: {exc}", file=sys.stderr, flush=True)

    def quota_loop(self) -> None:
        """Token limits of the cloud agents for the Forge badge, the wall, and prompt hooks."""
        sys.path.insert(0, str(ft.NOOBIA / "common/quota"))
        import quota
        while True:
            try:
                quota.refresh_all()
            except Exception as exc:  # noqa: BLE001
                print(f"quota: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            time.sleep(60)

    def wake_loop(self) -> None:
        """When a Noob's machine starts, check that the Noob is really awake (common/wakecheck)."""
        sys.path.insert(0, str(ft.NOOBIA / "common/wakecheck"))
        import wakecheck

        def rows():
            with self.lock:
                rows = {k: dict(v) for k, v in self.rows.items()}
                syra = self.machines.get("syra")
                if syra and time.time() - syra["checked_at"] < 120:
                    rows["rose"] = syra
                return rows
        wakecheck.loop(rows, self.stop)

    def council_loop(self) -> None:
        """The Council's clock: quiet + idle GPU for a minute -> ask; another minute -> close."""
        import council
        while not self.stop.is_set():
            try:
                done = council.tick()
                if done:
                    print(done, flush=True)
            except Exception as exc:
                print(f"council clock: {exc}", file=sys.stderr, flush=True)
            self.stop.wait(5)

    def morning(self) -> None:
        """Once per start: shutdown messages from before Nexus started are over."""
        try:
            for name in ft.end_the_night():
                print(f"told {name} that the night is over", flush=True)
        except Exception as exc:
            print(f"morning word failed: {exc}", file=sys.stderr, flush=True)

    def run(self) -> None:
        threading.Thread(target=self.morning, daemon=True, name="morning").start()
        threading.Thread(target=self.remote_loop, daemon=True, name="remote").start()
        threading.Thread(target=self.council_loop, daemon=True, name="council").start()
        threading.Thread(target=self.quota_loop, daemon=True, name="quota").start()
        threading.Thread(target=self.wake_loop, daemon=True, name="wake").start()
        print("forge-presence started", flush=True)
        while not self.stop.is_set():
            started = time.time()
            for noob in ft.NOOBS.values():
                if not noob.remote:
                    self.observe(noob)
            try:
                for msg_id, status in ft.deliver_waiting(self.current):
                    print(f"queued message {msg_id}: {status}", flush=True)
            except Exception as exc:
                print(f"queue delivery failed: {exc}", file=sys.stderr, flush=True)
            try:
                for msg_id, status in ft.deliver_held(self.current):
                    print(f"held message {msg_id}: {status}", flush=True)
            except Exception as exc:
                print(f"held delivery failed: {exc}", file=sys.stderr, flush=True)
            try:
                self.publish()
            except Exception as exc:
                print(f"publish failed: {exc}", file=sys.stderr, flush=True)
            self.stop.wait(max(0.2, LOCAL_S - (time.time() - started)))


def main() -> int:
    service = Service()
    signal.signal(signal.SIGTERM, lambda *_: service.stop.set())
    try:
        service.run()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
