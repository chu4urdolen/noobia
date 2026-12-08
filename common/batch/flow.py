"""Flow: the same steps for many things, like an assembly line. Rose's voice is the example it was made for.

                     +-> effects -+
    words -> speech -+            +-> (your program plays it)
                     +-> lights --+

    from flow import Flow
    voice = Flow("voice", by="Rose")
    speech = voice.step("speech", ["sh", "-c", "piper ... --output_file out/dry.wav < item"], needs=["piper"], at_once=1)
    voice.step("effects", ["sox", "in/speech/dry.wav", "out/wet.wav", ...], after=speech, needs=["sox"])
    voice.step("lights", ["python3", "levels.py"], files=["levels.py"], after=speech)
    for done in voice.run(sentences):               # comes out sentence by sentence, in order, as soon as each is ready
        play(done.file("effects", "wet.wav"), done.file("lights", "levels"))

Every step finds its thing in the file `item`, and the results of the steps it comes after in in/STEP/. It leaves its own results in out/.

How a step is controlled:
    after      the step, or list of steps, it waits for; steps that do not wait for each other run side by side
    at_once    how many things it may work on at the same time (no limit if left out); 1 also keeps them in order
    on         only on this machine; left out, the machine that should finish first
    needs      programs the machine must offer (see hosts.json)
    helper     instead of a command: a program that stays loaded (hosts.json); `output` names its file. It takes the thing itself, so it comes first
    urgent     short work that someone is waiting for, at most 10 s per thing: may run on a warmer chip where the machine allows it
    files, cpus, mem, seconds, work, gpu       as in batch.Work.task

What needs a loudspeaker, a lamp or a screen does not belong in a step (a step is in a sandbox): do it in the loop, as `play` above.
If a step fails, run() raises FlowError at that thing, and the rest is cancelled. Leaving the loop early cancels the rest too.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from batch import OVER, Work, paused  # noqa: E402


class FlowError(Exception):
    pass


class Done:
    """The results for one thing."""

    def __init__(self, number: int, item, folders: dict[str, Path]):
        self.number, self.item, self._folders = number, item, folders

    def file(self, step: str, name: str) -> Path:
        return self._folders[step] / "out" / name

    def text(self, step: str) -> str:
        return (self._folders[step] / "stdout").read_text(errors="replace")

    def facts(self, step: str) -> dict:
        """host, seconds, started, ended"""
        return json.loads((self._folders[step] / "result.json").read_text())


class Flow:
    def __init__(self, name: str, by: str = "Noob"):
        self.name, self.by, self._steps, self.job = name, by, {}, None

    def step(self, name: str, command=None, *, after=(), at_once: int | None = None, **options) -> str:
        after = [after] if isinstance(after, str) else list(after)
        if name in self._steps:
            raise ValueError(f"there is already a step {name}")
        if missing := [a for a in after if a not in self._steps]:
            raise ValueError(f"{name} comes after {', '.join(missing)}, which is not a step yet")
        if at_once is not None and at_once < 1:
            raise ValueError("at_once must be at least 1")
        self._steps[name] = {"command": command, "after": after, "at_once": at_once, "options": options}
        return name

    def submit(self, items) -> list[dict[str, int]]:
        """Hand in every step for every item; the task numbers, item by item."""
        items, work, numbers = list(items), Work(self.name, self.by), []
        for i, item in enumerate(items):
            mine = {}
            for name, step in self._steps.items():
                # At most N at once: item i waits until item i-N has left this step.
                limit = step["at_once"]
                mine[name] = work.task(f"{name}-{i}", step["command"], after=[mine[a] for a in step["after"]], behind=[numbers[i - limit][name]] if limit and i >= limit else [],
                                       data={"item": item if isinstance(item, bytes) else str(item).encode()}, turn=i, count=len(items),
                                       rename={mine[a]: a for a in step["after"]}, **step["options"])
            numbers.append(mine)
        self.job = work.submit()
        return numbers

    def run(self, items, timeout: float = 600):
        """Yield a Done for every item, in order, as soon as it is ready. `timeout`: the longest wait for one item."""
        items = list(items)
        if not items or not self._steps:
            return
        numbers, finished = self.submit(items), False
        try:
            for i, item in enumerate(items):
                folders = {name: self.job.folder / str(number) for name, number in numbers[i].items()}
                end = time.monotonic() + timeout
                for name, folder in folders.items():
                    self._wait(name, i, folder, numbers[i][name], end)
                finished = i == len(items) - 1
                yield Done(i, item, folders)
        finally:
            if not finished:
                self.job.cancel()

    def _wait(self, name: str, i: int, folder: Path, number: int, end: float) -> None:
        look = time.monotonic() + 3
        while True:
            try:
                result = json.loads((folder / "result.json").read_text())
            except (OSError, ValueError):
                result = {}
            if "ended" in result:
                if result["exit"] == 0 and not result["why"]:
                    return
                raise FlowError(f"{name} failed for item {i}: {result['why'] or self.job.output(number, 'stderr').strip()[-400:] or 'exit %s' % result['exit']}")
            if time.monotonic() > end:
                raise FlowError(f"{name} is not ready for item {i}: {result.get('why') or paused(folder) or 'too slow'}")
            if time.monotonic() > look:     # rarely: has the queue given up on it, or does something need starting again?
                state = self.job.tasks()[number]
                if state["state"] in OVER and state["state"] != "finished":
                    raise FlowError(f"{name} {state['state']} for item {i}: {state['why'] or 'see noobia-batch status %d' % self.job.number}")
                self.job.keep_going()
                look = time.monotonic() + 3
            time.sleep(0.01)
