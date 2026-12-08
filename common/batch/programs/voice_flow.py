#!/usr/bin/env python3
"""Rose's voice as a Flow, without sound and lights: prepares sentences and says when each one was ready to play.

    voice_flow.py "First sentence." "Second sentence." [--keep FOLDER]

This is a trial. Rose's real voice is rose/voice and does not use this.
"""
import argparse
import json
from pathlib import Path
import shutil
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from flow import Flow  # noqa: E402

PIPER = "/share/piper/bin/piper-tts/piper --model /share/piper/voices/en_GB/cori/high/en_GB-cori-high.onnx --output_file out/dry.wav < item"
# As in voice_stage.c, where the pitch is drawn anew for every sentence (10 to 160 cents lower).
EFFECTS = ("gain -3 pitch {pitch} chorus 0.5 0.9 50 0.4 0.25 2 -t 60 0.32 0.4 2.3 -t 40 0.3 0.3 1.3 -s "
           "reverse reverb 80 50 100 100 25 -1 reverse")


def voice(by="Gwyn", pitch=-60) -> Flow:
    flow = Flow("voice", by=by)
    speech = flow.step("speech", ["sh", "-c", PIPER], needs=["piper"], at_once=1, cpus=2, mem=1500, work=1)
    flow.step("effects", ["sox", "in/speech/dry.wav", "out/wet.wav", *EFFECTS.format(pitch=pitch).split()], after=speech, needs=["sox"], at_once=1, work=0.5)
    flow.step("lights", ["python3", "light_levels.py", "in/speech/dry.wav", "out/levels"], files=[HERE / "light_levels.py"], after=speech, at_once=1, work=0.2)
    return flow


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sentences", nargs="+")
    parser.add_argument("--keep", type=Path)
    args = parser.parse_args()
    started, first = time.time(), None
    for done in voice().run(args.sentences):
        row = {"sentence": done.number, "ready_s": round(time.time() - started, 2)}
        for step in ("speech", "effects", "lights"):
            facts = done.facts(step)
            row[step] = f"{facts['host']} {facts['started'] - started:.2f}-{facts['ended'] - started:.2f}"
        print(json.dumps(row), flush=True)
        if args.keep:
            args.keep.mkdir(parents=True, exist_ok=True)
            for step, name in (("speech", "dry.wav"), ("effects", "wet.wav"), ("lights", "levels")):
                shutil.copy(done.file(step, name), args.keep / f"{done.number}-{name}")
