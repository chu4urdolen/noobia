#!/usr/bin/env python3
"""Sensor-glitch cases for a V55-family image, run through rehearse_final_boot (about 4 min, offline).

Usage: rehearse_final_boot_glitches.py IMAGE   exit 0 only if every case behaves as wanted."""
import sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(Path(__file__).resolve().parent))
import rehearse_final_boot as r
img=Path(sys.argv[1]).read_bytes()
B,C="battery","soc"
cases={ # name: (batt, soc, events, timeout, want handover)
"clean":(34000,44000,[],150,True),
"battery unreadable for first 8 s":(34000,44000,[(0,B,"bad"),(8,B,34000)],150,True),
"soc unreadable for first 3 s":(34000,44000,[(0,C,"bad"),(3,C,44000)],150,True),
"battery bad 1 s in every 9 s":(34000,44000,[e for k in range(0,90,9) for e in ((k+2,B,"bad"),(k+3,B,34000))],170,True),
"soc bad 1 s in every 9 s":(34000,44000,[e for k in range(0,90,9) for e in ((k+1,C,"bad"),(k+2,C,44000))],170,True),
"hot battery 46, false cool 3 s in every 7 s":(46000,44000,[e for k in range(0,91,7) for e in ((k+2,B,34000),(k+5,B,46000))],90,False),
"hot soc 62, false cool 3 s in every 7 s":(34000,62000,[e for k in range(0,91,7) for e in ((k+2,C,44000),(k+5,C,62000))],90,False),
"battery never readable":(34000,44000,[(0,B,"bad")],120,False),
"battery at 5 %, charges to 25 % at 60 s":(34000,44000,[(0,"capacity",5),(60,"capacity",25)],240,True),
"battery unreadable for 60 s, then fine":(34000,44000,[(0,B,"bad"),(60,B,34000)],240,True),
"soc unreadable for 60 s, then fine":(34000,44000,[(0,C,"bad"),(60,C,44000)],240,True),
"soc 70 C from 6 s to 60 s, then cool":(34000,44000,[(6,C,70000),(60,C,44000)],240,True),
"hot battery 46, cools for good at 40 s":(46000,44000,[(40,B,34000)],200,True)}
with ThreadPoolExecutor(13) as ex:
    fs={n:(c[4],ex.submit(r.rehearse,img,*c[:4])) for n,c in cases.items()}
    bad=0
    for n,(w,f) in fs.items():
        o=f.result(); ok=o["handover_reached"]==w; bad+=not ok
        print(f"{'ok  ' if ok else 'MISS'} {n}: handover={o['handover_reached']} want={w} t={o['seconds']} health_ready={o['health_ready']} | {o['health_tail'][-1][:110]} | {[l for l in o['boot_log'] if l][-1][:70]}")
print("misses:",bad)
sys.exit(bool(bad))
