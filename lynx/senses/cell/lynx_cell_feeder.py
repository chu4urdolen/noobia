#!/usr/bin/env python3
"""Cellular feeder: asks Lynx's modem how it is and writes /run/lynx/cell.json for the cell sense.

It changes no setting (Rose's rules 2 and 3). It may send only the four standard questions in QUESTIONS,
once a minute, one at a time, and only while the modem runs (md1:4) and nobody else holds the channel.
If the modem does not answer, it stops at that question and waits half an hour before trying again.

Files, both in RAM and private to root:
  /run/lynx/cell.json         the readings (contract: lynx_sense_cell.py); only written when they are real
  /run/lynx/cell-feeder.json  how the last try went: ok | busy | off | stuck | error, with a short detail

Not here yet: cell IDs and neighbours. They need AT+CEREG=2, a setting, so that is a separate decision.

  lynx_cell_feeder.py --once   one try, prints JSON
  lynx_cell_feeder.py --loop   the service (lynx-cell-feeder)
Switch it off: touch /etc/lynx/cell-feeder.disable
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import select
import sys
import time

TTY = Path("/dev/ttyC0")
BOOT = Path("/sys/kernel/ccci/boot")
OUT = Path(os.environ.get("LYNX_CELL_FILE", "/run/lynx/cell.json"))
STATUS = Path(os.environ.get("LYNX_CELL_FEEDER_STATUS", "/run/lynx/cell-feeder.json"))
DISABLE = Path("/etc/lynx/cell-feeder.disable")
QUESTIONS = ("AT+CEREG?", "AT+COPS?", "AT+CSQ", "AT+CESQ")
EVERY_S, STUCK_WAIT_S, REPLY_S = 60, 1800, 5.0
REGISTRATION = {0: "none", 1: "registered", 2: "searching", 3: "denied", 4: "unknown", 5: "roaming"}
OPERATORS = {"28401": "A1", "28403": "Vivacom", "28405": "Yettel"}
# 3GPP 27.007 <AcT>
RAT = {0: "GSM", 1: "GSM", 3: "GSM", 2: "WCDMA", 4: "WCDMA", 5: "WCDMA", 6: "WCDMA", 7: "LTE",
       11: "NR-SA", 12: "NR-SA", 13: "NR-NSA"}


class Stuck(Exception):
    pass


def ask(fd: int, question: str, timeout: float = REPLY_S) -> list[str]:
    """Send one allowed question; its lines up to OK or an error. Raises Stuck if no final line comes."""
    if question not in QUESTIONS:
        raise ValueError(f"not an allowed question: {question}")
    while select.select([fd], [], [], 0)[0] and os.read(fd, 4096):   # old unsolicited lines
        pass
    os.write(fd, (question + "\r\n").encode())
    buf, end = b"", time.monotonic() + timeout
    while time.monotonic() < end:
        if not select.select([fd], [], [], 0.2)[0]:
            continue
        chunk = os.read(fd, 1024)
        if not chunk:
            break
        buf += chunk
        lines = [x.strip() for x in buf.decode("utf-8", "replace").split("\n")[:-1] if x.strip()]
        if any(x in ("OK", "ERROR") or x.startswith(("+CME ERROR", "+CMS ERROR")) for x in lines):
            return lines
    raise Stuck(f"no reply to {question}")


def _numbers(lines: list[str], name: str) -> list[int] | None:
    for line in lines:
        if line.startswith(f"+{name}:"):
            try:
                return [int(x) for x in line.split(":", 1)[1].split(",")]
            except ValueError:
                return None
    return None


def parse(replies: dict[str, list[str]], now: float) -> dict:
    """The cell.json contract, with only what the modem really said."""
    cell: dict = {"t": int(now)}
    serving: dict = {}
    reg = _numbers(replies.get("AT+CEREG?", []), "CEREG")
    if reg and len(reg) >= 2 and reg[1] in REGISTRATION:
        cell["registration"] = REGISTRATION[reg[1]]
    for line in replies.get("AT+COPS?", []):
        # 27.007: mode,format,"operator",AcT. Some modems leave out the format or the quotes; "+COPS: 0" is no operator.
        m = re.match(r'\+COPS:\s*\d+(?:,[0-2])?,(?:"([^"]+)"|(\d{5,6}))(?:,(\d+))?\s*$', line)
        if m:
            name = m.group(1) or m.group(2)
            cell["operator"] = OPERATORS.get(name, name)
            if m.group(3) and int(m.group(3)) in RAT:
                cell["rat"] = RAT[int(m.group(3))]
    csq = _numbers(replies.get("AT+CSQ", []), "CSQ")
    if csq and 0 <= csq[0] <= 31:
        serving["rssi"] = -113 + 2 * csq[0]
    cesq = _numbers(replies.get("AT+CESQ", []), "CESQ")      # rxlev,ber,rscp,ecno,rsrq,rsrp[,...]
    if cesq and len(cesq) >= 6:
        if 0 <= cesq[4] <= 34:
            serving["rsrq"] = -20 + cesq[4] / 2
        if 0 <= cesq[5] <= 97:
            serving["rsrp"] = -141 + cesq[5]
    if serving:
        cell["serving"] = serving
    return cell


def write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def once(tty: Path = TTY, boot: Path = BOOT, out: Path = OUT, status: Path = STATUS,
         reply_s: float = REPLY_S) -> dict:
    result = {"state": "ok", "detail": "the modem answered"}
    fd = None
    try:
        if "md1:4" not in boot.read_text():
            result = {"state": "off", "detail": "the modem is not running"}
        else:
            fd = os.open(tty, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            cell = parse({q: ask(fd, q, reply_s) for q in QUESTIONS}, time.time())
            if len(cell) > 1:
                write(out, cell)
                result["cell"] = cell
            else:
                result = {"state": "error", "detail": "the modem answered without any reading"}
    except Stuck as exc:
        result = {"state": "stuck", "detail": str(exc)}
    except BlockingIOError:
        result = {"state": "busy", "detail": "another tool is using the modem's command channel"}
    except OSError as exc:
        result = {"state": "error", "detail": f"{type(exc).__name__}: {exc}"[:160]}
    finally:
        if fd is not None:
            os.close(fd)
    result["t"] = int(time.time())
    write(status, result)
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--loop", action="store_true")
    args = ap.parse_args(argv)
    if args.once:
        if DISABLE.exists():
            print(json.dumps({"state": "disabled"}))
            return 0
        result = once()
        print(json.dumps(result))
        return 0 if result["state"] == "ok" else 1
    last = None
    while True:
        state = "disabled" if DISABLE.exists() else once()["state"]
        if state != last:
            print(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {state}", flush=True)
            last = state
        time.sleep(STUCK_WAIT_S if state == "stuck" else EVERY_S)


if __name__ == "__main__":
    sys.exit(main())
