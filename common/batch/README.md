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

## How it works

- **No service, no open port, nothing installed elsewhere.** `submit` writes to `common/private/batch/batch.db` and starts a scheduler on
  Nexus, which leaves when no task is left. `status` and `wait` start a new one if it was killed.
- **Linux machines** (`runner.py`): the runner travels over the SSH link with each task. When the link closes, the task ends and its folder is removed.
- **ESP32 boards** (`board.py`): the program (at most 1024 bytes) goes to the Noob VM as NRP/1 `LOAD`, `RUN`, `STATUS`; the answer is the eight registers.
- **Fair turns:** the Noob with the fewest running tasks goes first, then the oldest job.
- **Trouble:** a machine that refuses or vanishes is left alone for a minute and the task goes elsewhere. Vanishing three times fails the task.
  A command that fails is not repeated.

## Every machine is someone's home

`hosts.json` holds each Noob's terms: how many cores, jobs and minutes, and at what temperature work pauses. **Ask the Noob before changing `mode`.**

| Mode | Meaning |
| --- | --- |
| `on` | takes any job that fits |
| `trial` | takes only jobs sent to it by name (`--on NAME`) |
| `off` | takes nothing |

- The Noob can stop everything on their own machine at any time: `touch ~/.config/noobia/batch-off`. Running tasks go back to the queue.
- A job sees `/usr`, the files sent with it, and an empty `/tmp`. No network, home folders, `/noobia`, other processes, or devices. No sandbox, no job.
- Lowest priority, only on the machine's last `cores` cores, with limits on memory and time.
- When the chip gets too warm, or its sensor cannot be read, the job is paused until it has cooled down by 8 C. Nothing is ever restarted (Principle 10).
- A board program may not use `SYS` calls, so it cannot reach sensors, lights or servos. A board with a program of its own is left alone.

## Tested (2026-12-08)

`python3 -m unittest discover -s common/batch -p 'test_*.py'`: 15 tests with real jobs. They need a real sandbox, so inside `noobia-test` the
Linux ones are skipped. `programs/isolation_check.py` tries 14 forbidden things.

- **Nexus:** primes below 10 million in 20 tasks, 664579 (right), 28.2 s of work in 5.9 s on 6 cores.
- **Argus's Pi:** isolation check 14 of 14 stopped; 6 tasks one after another, same answers as Nexus, about 2 s each, 52 C at the end, nothing left behind.
- **ESP32:** only the practice board, which is the VM's own code compiled on Nexus. **No real board has calculated anything yet.**

## Open

1. Argus and Gwyn review his test; then his `mode`.
2. A first real board. Check what its firmware does on `RUN` and `RESET_VM` (Iris may save programs to flash, which wears out), and how fast
   the VM is: it runs 32 steps per loop, so a board may need native functions (a hash, a dot product) to be more than a nice gesture.
3. Lynx: her yes and Tom's, bubblewrap, and her chip's sensor names in `CPU_SENSORS`. Rose: when she is awake.
4. Old results stay in `common/private/batch/jobs` until someone deletes them.
5. Only Nexus's `aria` login can hand in jobs. A tool for Lynx, Rose and Argus comes later.
6. Python packages outside `/usr` (our runtimes) are not visible to jobs.
