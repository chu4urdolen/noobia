"""Rose's light pattern from a 16-bit WAV: one brightness (20-255) per 0.125 s, the same bytes as rose/voice/voice_stage.c writes.
Usage: light_levels.py IN.wav OUT"""
import array
import math
import struct
import sys
import wave

with wave.open(sys.argv[1]) as sound:
    assert sound.getsampwidth() == 2
    channels, per = sound.getnchannels(), max(1, int(sound.getframerate() * 0.125))
    samples = array.array("h", sound.readframes(sound.getnframes()))
loud = []
for begin in range(0, len(samples), per * channels):
    part = samples[begin:begin + per * channels]
    loud.append(math.sqrt(sum(s * s for s in part) / len(part)))
most = max([1.0, *loud])
with open(sys.argv[2], "wb") as out:
    out.write(b"RVL1" + struct.pack("<I", len(loud)) + bytes(int(20.0 + x / most * 235.0) for x in loud))
