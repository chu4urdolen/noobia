# noobia-batch: calculating together

Hand in many small calculations; Noobia's idle machines work on them. The idea is LSF's, the size is ours. Tom's wish, 2026-12-08.

```sh
noobia-batch submit --array 0-19 --file work.py -- python3 work.py {i}   # 20 tasks; {i} is the task's number
noobia-batch wait 5        # exit 0 all done, 1 something failed, 3 not finished yet
noobia-batch result 5      # what the tasks printed, in order; --files lists what they wrote to out/
noobia-batch submit --array 1-9 --board programs/count_primes.asm        # the same for ESP32 boards
noobia-batch status | cancel JOB | hosts
```

A good job is many independent pieces of a few seconds to minutes. Fractions of a second drown in the start-up, and pieces that must talk
to each other do not fit. Work for the GPU goes to Ollama as before.

## Chains

"Run B when A is done", from Python. B finds A's output in `in/A/` (its `out/` files and its `stdout`). Tasks that do not wait for each
other run side by side. If A fails, B is not started.

```python
import sys; sys.path.insert(0, "/noobia/common/batch")
from batch import Work
work = Work("voice", by="Rose")
speech = work.task("speech", ["python3", "speak.py"], files=["speak.py"])
work.task("effects", ["python3", "effects.py"], files=["effects.py"], after=[speech])
work.task("lights", ["python3", "lights.py"], files=["lights.py"], after=[speech])   # beside effects
job = work.submit(); job.wait(); print(job.tasks())
```

`programs/matrix.py demo` is a complete example: blocks side by side, then one task that joins and checks them.

## Flows: the same chain for many things

`flow.py` is an assembly line: sentences, pictures or songs go through the same steps, and come out in order, each as soon as it is ready.

```python
from flow import Flow
voice = Flow("voice", by="Rose")
speech = voice.step("speech", [...], needs=["piper"], at_once=1)   # one sentence at a time
voice.step("effects", [...], after=speech, needs=["sox"])          # effects and lights both start from the raw voice,
voice.step("lights", [...], after=speech)                          # side by side
for done in voice.run(sentences):
    play(done.file("effects", "wet.wav"), done.file("lights", "levels"))
```

`after` makes the fork, `at_once` the queue, `on` ties a step to a machine, `needs` names programs the machine must offer (`share` and `has` in
`hosts.json`; a shared folder is `/share/NAME` in the sandbox). Loudspeakers and lamps belong in the loop, not in a step.

- **`helper="cori"`** instead of a command: a program that stays loaded between tasks (`helper.py`, `helpers` in `hosts.json`). `cori` is Piper with Rose's
  voice: 170 MB while it waits, no processor time, gone after 15 idle minutes. Same sandbox as every task, one request at a time; if it crashes, hangs or
  is cancelled, the next task gets a fresh one. So far only on Nexus.
- **`urgent=True`**: short work that someone is waiting for, at most 10 s per task. On Nexus it may run until the chip is at 90 C instead of 85 (Tom,
  2026-12-08; `urgent_c`). Other machines keep their own limit.

## How it works

- **The queue is [HyperQueue](https://github.com/It4innovations/hyperqueue)** (MIT), a small relative of LSF: waiting, dependencies, cores, memory,
  lost workers. The first version had its own scheduler; this one is better and others maintain it.
- **Everything of HyperQueue runs on Nexus.** Each machine has a worker process *on Nexus* that reaches it over SSH (`runner.py`) or NRP/1 (`board.py`).
  So nothing is installed on the other machines, files travel with the task, and it works with Alpine too. The server's port is closed to the
  network by Nexus's firewall, and it needs the key in `common/private/batch/server`.
- **No service to look after.** Every command starts what is missing: server, workers, after a crash or a restart of Nexus too. Jobs are in a journal.
  Workers leave after 10 idle minutes; the server stays (about 15 MB).
- **Which machine?** `noobia-batch measure NAME` records a machine's speed, its start-up time and its connection. A task prefers the machine that
  should finish it first: sending plus calculating. A machine so slow that the fastest one would have done everything in the meantime is left
  out. `--work` is your guess how long one task takes on Nexus. The ranking does not know a machine's matrix speed or current load yet.
- **Graphics card:** `--gpu` (one job at a time, only Nexus). CuPy is there. Qwen leaves about 3.5 GB of its memory free: keep jobs small and short.
- **ESP32 boards:** the program (at most 1024 bytes) goes to the Noob VM as `LOAD`, `RUN`, `STATUS`; the answer is the eight registers. A cancelled job stops and empties the board.
- **Trouble:** too warm or too little memory: the task waits there. Switched off or unreachable: the machine is left alone for a minute and the task
  goes elsewhere. Vanishing three times fails the task. A command that fails is not repeated.

## Every machine is someone's home

`hosts.json` holds each Noob's terms: how many cores, jobs and minutes, and at what temperature work pauses. **Ask the Noob before changing `mode`.**

| Mode | Meaning |
| --- | --- |
| `on` | takes any job that fits |
| `trial` | takes only jobs sent to it by name (`--on NAME`) |
| `off` | takes nothing |

- The Noob can stop everything on their own machine at any time: `touch ~/.config/noobia/batch-off`. Running tasks go back to the queue.
- A job sees `/usr`, the machine's maths libraries if `hosts.json` names a `venv`, the files sent with it, and an empty `/tmp`. No network, home folders, `/noobia`, other processes, or devices. No sandbox, no job.
- Lowest priority, only on the machine's last `cores` cores, with limits on memory and time.
- When the chip gets too warm, or its sensor cannot be read, the job is paused until it has cooled down by 8 C (or to `resume_c`), and `status` says so. Nothing is ever restarted (Principle 10).
- A board program may not use `SYS` calls, so it cannot reach sensors, lights or servos. A board with a program of its own is left alone.

## Tested (2026-12-08)

`python3 -m unittest discover -s common/batch -p 'test_*.py'`: 25 tests with real jobs, also repeated with the processor kept busy. They need a real
sandbox, so inside `noobia-test` the Linux ones are skipped. `programs/isolation_check.py` tries 14 forbidden things.

Two matrices multiplied in blocks, each answer checked (`programs/matrix.py demo`):

| Size | Where | Multiplying alone, all blocks added up | All blocks done after | Whole chain with the check |
| --- | --- | --- | --- | --- |
| 6000 x 6000 | Nexus, 12 blocks, 6 at a time | 4.5 to 6.7 s | 2.4 to 3.5 s | 5.2 s |
| 6000 x 6000 | graphics card, 4 blocks | 0.009 s | 5.2 to 7.6 s | 9.3 s |
| 3000 x 3000 | Nexus, 6 blocks | 0.6 s | 0.6 s | not measured again after a fix |
| 3000 x 3000 | Argus's Pi, 6 blocks, one at a time | 24 s | 53 s | 59 s |

- The card multiplies hundreds of times faster, but each of these tasks spends over a second on making its matrices, loading CUDA and writing the result.
  The card pays off when one task gives it a lot to do.
- The Pi's numpy reaches 2 GFLOP/s per core, Nexus's about 90: probably Debian's plain maths library. `libopenblas0` might help; that is Argus's decision.
  On his Pi, half of the time went into sending results back (1.2 MB/s), so a cable would help too. He was at 44 to 47 C.
- Argus's Pi also passed the isolation check (14 of 14 stopped) and counted primes with the same answers as Nexus.
- **Rose's voice as a Flow** (`programs/voice_flow.py`, silent, only on Nexus, four sentences) against her real program `rose-voice` on the same
  machine, five times alternating, at 63 to 70 C:

  | | First sentence ready | All four ready |
  | --- | --- | --- |
  | `rose-voice` today | 0.9 to 1.5 s | 3.4 to 5.5 s |
  | Flow, Piper already loaded | 0.6 to 1.1 s | 1.9 to 3.2 s |

  The Flow was first in 4 of 5 pairs for the first sentence and in all 5 for all four. When Piper has to be loaded first, the first sentence takes about
  1.1 s. Without the helper the Flow was slower than her own program. Light patterns: the same bytes as her own code makes. The sound was not listened
  to. Not tried: the urgent limit on a really hot chip, and Nexus, Rose and Argus together over the network.
- **ESP32:** only the practice board, which is the VM's own code compiled on Nexus. **No real board has calculated anything yet.**

## Open

1. Argus and Gwyn review his tests. Until he agrees to regular work he is `off` here, and `batch-off` is set on his Pi.
2. Rose's voice: ready to be tried with her when she is awake. Missing: handing in from Syra, playing and Hue in the loop, a fallback when Nexus is away,
   and her yes. Her present voice stays until then.
3. A first real board. Check what its firmware does on `RUN` and `RESET_VM` (Iris may save programs to flash, which wears out), and how fast
   the VM is: it runs 32 steps per loop, so a board may need native functions (a hash, a dot product) to be more than a nice gesture.
4. Lynx: her yes and Tom's, bubblewrap, and her chip's sensor names in `CPU_SENSORS`. Rose: when she is awake.
5. Ranking by kind of work (a matrix is not a loop) and by what tasks really took, instead of the `--work` guess.
6. Old results stay in `common/private/batch/jobs` until someone deletes them.
7. Only Nexus's `aria` login can hand in jobs. A tool for Lynx, Rose and Argus comes later.
