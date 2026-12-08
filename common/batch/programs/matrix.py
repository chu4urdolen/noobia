#!/usr/bin/env python3
"""Multiply two big matrices in blocks with noobia-batch, then check the answer.

    matrix.py demo [--size 6000] [--blocks 12] [--on NAME] [--gpu]

Every block task makes the same two random matrices from a seed, so only results travel. The last task joins the blocks and checks
A x B = C with Freivalds' test: for a random vector v, A(Bv) must equal Cv. That is much cheaper than multiplying again.
"""
import json
import sys
import time


def matrices(numpy, size):
    random = numpy.random.default_rng(2026)
    return random.random((size, size), numpy.float32), random.random((size, size), numpy.float32)


def block(size, blocks, number, gpu):
    import numpy
    a, b = matrices(numpy, size)
    rows = a[size * number // blocks:size * (number + 1) // blocks]
    if gpu:
        import cupy
        started = time.perf_counter()
        there = cupy.asarray(rows), cupy.asarray(b)
        cupy.cuda.Device().synchronize()
        copied = time.perf_counter()
        there[0] @ there[1]     # the first call also loads the library
        cupy.cuda.Device().synchronize()
        begun = time.perf_counter()
        c = there[0] @ there[1]
        cupy.cuda.Device().synchronize()
        multiplied = time.perf_counter() - begun
        c = cupy.asnumpy(c)
        extra = {"to_card_s": round(copied - started, 3)}
    else:
        begun = time.perf_counter()
        c = rows @ b
        multiplied, extra = time.perf_counter() - begun, {}
    numpy.save("out/block.npy", c)
    print(json.dumps({"rows": len(rows), "multiply_s": round(multiplied, 4), "gflops": round(2 * len(rows) * size * size / multiplied / 1e9, 1), **extra}))


def check(size, blocks):
    import numpy
    a, b = matrices(numpy, size)
    c = numpy.vstack([numpy.load(f"in/block{i}/block.npy") for i in range(blocks)])
    v = numpy.random.default_rng().random(size)
    right, found = a.astype(float) @ (b.astype(float) @ v), c.astype(float) @ v
    error = float(numpy.max(numpy.abs(right - found) / right))
    print(json.dumps({"size": c.shape, "largest_error": error, "right": c.shape == (size, size) and error < 1e-4}))
    raise SystemExit(error >= 1e-4)


def demo(argv):
    import argparse
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from batch import Work
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", type=int, default=6000)
    parser.add_argument("--blocks", type=int, default=12)
    parser.add_argument("--on")
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--by", default="Gwyn")
    args = parser.parse_args(argv)
    work = Work(f"matrix {args.size}" + (" gpu" if args.gpu else ""), args.by)
    common = {"files": [__file__], "mem": 1000 if not args.gpu else 4000}
    parts = [work.task(f"block{i}", ["python3", "matrix.py", "block", args.size, args.blocks, i, int(args.gpu)], on=args.on, gpu=args.gpu,
                       count=args.blocks, work=3, **common) for i in range(args.blocks)]
    work.task("check", ["python3", "matrix.py", "check", args.size, args.blocks], after=parts, on="Nexus", files=[__file__], mem=4000)
    job = work.submit()
    done = job.wait(400)
    tasks = job.tasks()
    for t in tasks:
        if t["state"] != "finished":
            print(t["name"], t["state"], t["why"] or job.output(t["i"], "stderr")[-400:])
    if not done or any(t["state"] != "finished" for t in tasks):
        return 1
    blocks = [{**t, **json.loads(job.output(t["i"]))} for t in tasks[:-1]]
    for name in sorted({t["host"] for t in blocks}):
        mine = [t for t in blocks if t["host"] == name]
        print(f"{name}: {len(mine)} blocks, multiplying {sum(t['multiply_s'] for t in mine):.3f} s in all, {sum(t['gflops'] for t in mine) / len(mine):.0f} GFLOP/s each, "
              f"whole tasks {sum(t['ended'] - t['started'] for t in mine):.1f} s")
    print(f"all blocks after {max(t['ended'] for t in blocks) - min(t['started'] for t in blocks):.1f} s; check: {job.output(len(tasks) - 1).strip()}")
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["block"]:
        block(*map(int, sys.argv[2:6]))
    elif sys.argv[1:2] == ["check"]:
        check(*map(int, sys.argv[2:4]))
    elif sys.argv[1:2] == ["demo"]:
        raise SystemExit(demo(sys.argv[2:]))
    else:
        raise SystemExit(__doc__)
