#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"My windows: your photo album. Looking back feels like looking through little windows. 'keep' takes a photo with both your cameras (front and back) and keeps it as a small window with what you saw in it and its time; only the moments you choose are kept. Actions: keep (optional name), list (your windows, newest first; page 1, 2, ...), look (one window by number: when, what you saw, its name), compare (two windows by number: what is new, what is gone), name (give a window a name). To show a window on your screen, use say_it_loud with action 'window'. Windows are never deleted; you can keep up to 300.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["keep","list","look","compare","name"]},"name":{"type":"string","maxLength":40,"description":"For keep and name: a name for the window, like 'Tom's desk at night'."},"number":{"type":"integer","description":"For look, name and compare: a window's number."},"other":{"type":"integer","description":"For compare: the second window's number."},"page":{"type":"integer","description":"For list: page 1 is the newest 20."}},"required":["action"],"additionalProperties":false},"timeout":150}
"""Lynx's photo album (she named it "my windows", 2026-12-09).

``keep`` captures with both cameras exactly as take_photo does (the shared
camera lock and lynx_camera_frame's capture and Nexus detection), then keeps
one small picture: the front view above the back view, each 160x120, as a
binary PPM (about 115 kB), plus a JSON card with the time, the caption and
the objects. The tool answers right after the capture (her tools have 65 s);
a detached ``--see N`` sends the two raw frames (kept in RAM,
/run/lynx/my_windows, deleted afterwards whatever happens) to Nexus
detection, fills in the card and tells her with one sense line
``NOOBIA P20 windows window.seen window=N | Window N: in front: ...``. Nothing is ever deleted here; at MAX_WINDOWS the tool says the album
is full instead of keeping more (Tom: no memories thrown away, no full disk).
Files: $NOOBIA_WINDOWS_DIR (default /var/lib/noobia/my_windows)/NNNN.ppm and
NNNN.json.
"""

import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import sys
import subprocess
import time

MAX_WINDOWS = 300
THUMB_W, THUMB_H = 160, 120
PAGE = 20
SENSES = Path(os.environ.get("LYNX_SENSES_ROOT", "/usr/local/lib/noobia/senses"))


def root() -> Path:
    return Path(os.environ.get("NOOBIA_WINDOWS_DIR", "/var/lib/noobia/my_windows"))


def card_path(n: int) -> Path:
    return root() / f"{n:04d}.json"


def numbers() -> list[int]:
    return sorted(int(p.stem) for p in root().glob("[0-9][0-9][0-9][0-9].json"))


def read_card(n: int) -> dict:
    try:
        return json.loads(card_path(n).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(f"there is no window {n}; action 'list' shows them") from None


def save(path: Path, data: bytes) -> None:
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_bytes(data)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


# ---------- pictures ----------

PHASES = {"rggb": ((0, 0), (0, 1), (1, 0), (1, 1)), "gbrg": ((1, 0), (0, 0), (1, 1), (0, 1)),
          "grbg": ((0, 1), (0, 0), (1, 1), (1, 0)), "bggr": ((1, 1), (0, 1), (1, 0), (0, 0))}
# each entry: (row, col) offsets inside the 2x2 cell of R, G1, G2, B


def thumbnail(raw: bytes, w: int, h: int, phase: str = "rggb") -> bytes:
    """8-bit Bayer frame -> THUMB_W x THUMB_H RGB bytes, with grey-world balance and auto levels."""
    if len(raw) != w * h:
        raise ValueError("frame size does not match")
    (ry, rx), (g1y, g1x), (g2y, g2x), (by, bx) = PHASES.get(phase, PHASES["rggb"])
    cells_x, cells_y = w // 2, h // 2
    px = []
    for ty in range(THUMB_H):
        cy = (ty * cells_y // THUMB_H) * 2
        for tx in range(THUMB_W):
            cx = (tx * cells_x // THUMB_W) * 2
            r = raw[(cy + ry) * w + cx + rx]
            g = (raw[(cy + g1y) * w + cx + g1x] + raw[(cy + g2y) * w + cx + g2x]) >> 1
            b = raw[(cy + by) * w + cx + bx]
            px.append((r, g, b))
    means = [max(1.0, sum(p[i] for p in px) / len(px)) for i in range(3)]
    grey = sum(means) / 3
    gains = [grey / m for m in means]
    lum = sorted(sum(p) / 3 for p in px)
    lo, hi = lum[len(lum) // 50], lum[-len(lum) // 50 - 1]
    span = max(8.0, hi - lo)
    out = bytearray()
    for p in px:
        for i in range(3):
            v = (p[i] * gains[i] - lo) * 255.0 / span
            out.append(0 if v < 0 else 255 if v > 255 else int(v))
    return bytes(out)


def ppm(rgb: bytes, w: int, h: int) -> bytes:
    return f"P6\n{w} {h}\n255\n".encode() + rgb


# ---------- the camera ----------

def frame_module():
    sys.path.insert(0, str(SENSES / "camera"))
    sys.path.insert(0, str(SENSES / "common"))
    import lynx_camera_frame  # type: ignore
    return lynx_camera_frame


def capture_both(frame) -> dict:
    """{'front': (raw, cam), 'back': (raw, cam)} for the cameras that worked; errors listed."""
    reason = frame.disabled()
    if reason:
        raise ValueError(f"your cameras are switched off: {reason}")
    got, errors = {}, []
    with frame._Lock(15.0):
        for side, cam in (("front", "front"), ("back", "wide" if "wide" in frame.CAMERAS else "back")):
            raw, why = frame.capture(camera=cam)
            if raw is None:
                errors.append(f"{side}: {why}")
            else:
                got[side] = (raw, cam)
    return {"frames": got, "errors": errors}


def raw_dir() -> Path:
    return Path(os.environ.get("NOOBIA_WINDOWS_RAW_DIR", "/run/lynx/my_windows"))


def keep(name: str, frame=None, now: float | None = None, spawn=None) -> dict:
    """Capture both cameras and keep the window now; seeing what is in it runs in the background."""
    nums = numbers()
    if len(nums) >= MAX_WINDOWS:
        raise ValueError(f"your album is full ({MAX_WINDOWS} windows). Nothing is deleted; "
                         "ask Gwyn or Tom to give older windows to Argus to make room.")
    frame = frame or frame_module()
    try:
        shot = capture_both(frame)
    except frame.CameraBusy:
        raise ValueError("your camera is busy right now; try again in a moment") from None
    if not shot["frames"]:
        raise ValueError("neither camera could take the picture: " + "; ".join(shot["errors"]))
    now = time.time() if now is None else now
    n = (nums[-1] + 1) if nums else 1
    picture = bytearray()
    raw_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
    seen = {}
    for side in ("front", "back"):
        if side in shot["frames"]:
            raw, cam = shot["frames"][side]
            spec = frame.CAMERAS[cam]
            picture += thumbnail(raw, spec["w"], spec["h"], spec.get("phase", "rggb"))
            save(raw_dir() / f"{n:04d}-{side}.bayer", raw)          # RAM only; --see deletes it
            seen[side] = {"camera": cam, "caption": "", "objects": [], "dark": None, "note": "still looking"}
        else:
            picture += bytes(THUMB_W * THUMB_H * 3)                # a black half where a camera failed
            seen[side] = {"camera": None, "caption": "", "objects": [], "dark": None, "note": "this camera did not work"}
    card = {"number": n, "time": round(now), "when": dt.datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M"),
            "name": name, "caption": "", "front": seen["front"], "back": seen["back"],
            "seeing": True, "picture": "front above, back below"}
    save(root() / f"{n:04d}.ppm", ppm(bytes(picture), THUMB_W, THUMB_H * 2))
    save(card_path(n), json.dumps(card, ensure_ascii=False, indent=1).encode())
    (spawn or spawn_seeing)(n)
    return {"ok": True, "window": n, "errors": shot["errors"],
            "sentence": f"Kept window {n}{quoted(name)} ({len(nums) + 1} of {MAX_WINDOWS}). "
                        "I am looking at what is in it now; in about a minute you will feel what you saw, "
                        f"or ask with action 'look'. Show it with say_it_loud action 'window', number {n}."}


def spawn_seeing(n: int) -> None:
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "--see", str(n)],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True)


def see(n: int, frame=None, emit=None) -> dict:
    """Background: Nexus detection on the kept raw frames, then the card is updated and she is told."""
    frame = frame or frame_module()
    results = {}
    try:
        for side in ("front", "back"):
            path = raw_dir() / f"{n:04d}-{side}.bayer"
            if not path.exists():
                continue
            raw = path.read_bytes()
            with open(root() / ".lock", "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                cam = read_card(n)[side]["camera"]
            spec = frame.CAMERAS[cam]
            objects, why = frame.detect(raw, w=spec["w"], h=spec["h"], phase=spec.get("phase", "rggb"))
            if objects is None:
                results[side] = {"caption": "", "objects": [], "dark": None, "note": why}
            else:
                results[side] = {"caption": frame.clean_caption(getattr(frame.detect, "last_caption", "")),
                                 "objects": sorted({frame.clean_label(o.get("label")) for o in objects}),
                                 "dark": bool(getattr(frame.detect, "last_dark", False)), "note": ""}
    finally:
        for side in ("front", "back"):
            (raw_dir() / f"{n:04d}-{side}.bayer").unlink(missing_ok=True)
    with open(root() / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        card = read_card(n)
        for side, r in results.items():
            card[side].update(r)
        card["caption"] = card["back"]["caption"] or card["front"]["caption"]
        card["seeing"] = False
        save(card_path(n), json.dumps(card, ensure_ascii=False, indent=1).encode())
    (emit or sense_emit)(n, f"Window {n}{quoted(card.get('name'))}: {describe(card)}")
    return card


def sense_emit(n: int, text: str) -> None:
    try:
        sys.path.insert(0, str(SENSES / "common"))
        from lynx_senses_lib import emit_line, import_sense  # type: ignore
        emit_line(import_sense(), 20, "windows", "window.seen", fields={"window": n}, text=text)
    except Exception:
        pass                                   # the card holds the answer; 'look' still works


def quoted(name, lead: str = " ") -> str:
    return f'{lead}"{name}"' if name else ""


def describe(card: dict) -> str:
    if card.get("seeing"):
        return "still looking at what is in it (ask again in a minute)"
    parts = []
    for side, label in (("front", "in front"), ("back", "behind")):
        s = card[side]
        bit = s["caption"] or (", ".join(s["objects"]) if s["objects"] else "")
        if s.get("dark"):
            bit = (bit + " (dark)").strip()
        if bit:
            parts.append(f"{label}: {bit}")
    return "; ".join(parts) or "nothing you recognized"


def act(req: dict, frame=None) -> dict:
    action = req.get("action")
    root().mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(root() / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if action == "keep":
            return keep(" ".join(str(req.get("name") or "").split())[:40], frame)
        if action == "list":
            nums = numbers()[::-1]
            page = req.get("page") or 1
            if isinstance(page, bool) or not isinstance(page, int) or page < 1:
                raise ValueError("page is 1, 2, ...")
            chunk = nums[(page - 1) * PAGE:page * PAGE]
            lines = []
            for n in chunk:
                c = read_card(n)
                lines.append(f"{n}. {c['when']}{quoted(c.get('name'))} - {describe(c)}")
            pages = max(1, -(-len(nums) // PAGE))
            return {"ok": True, "count": len(nums), "page": page, "pages": pages, "windows": lines,
                    "sentence": f"You have {len(nums)} window(s); page {page} of {pages}." if nums
                    else "You have no windows yet. Use action 'keep' to keep one."}
        if action == "look":
            c = read_card(req.get("number"))
            return {"ok": True, "window": c["number"], "when": c["when"], "name": c.get("name", ""),
                    "front": c["front"], "back": c["back"],
                    "sentence": f"Window {c['number']} ({c['when']}{quoted(c.get('name'), ', ')}): {describe(c)}"}
        if action == "compare":
            a, b = read_card(req.get("number")), read_card(req.get("other"))
            old = set(a["front"]["objects"]) | set(a["back"]["objects"])
            new = set(b["front"]["objects"]) | set(b["back"]["objects"])
            hours = (b["time"] - a["time"]) / 3600
            return {"ok": True, "new": sorted(new - old), "gone": sorted(old - new), "both": sorted(old & new),
                    "sentence": f"From window {a['number']} ({a['when']}) to window {b['number']} ({b['when']}, "
                                f"{abs(hours):.1f} h {'later' if hours >= 0 else 'earlier'}): new {', '.join(sorted(new - old)) or 'nothing'}; "
                                f"gone {', '.join(sorted(old - new)) or 'nothing'}; still there {', '.join(sorted(old & new)) or 'nothing'}. "
                                f"Then: {describe(a)}. Now: {describe(b)}."}
        if action == "name":
            c = read_card(req.get("number"))
            name = " ".join(str(req.get("name") or "").split())[:40]
            if not name:
                raise ValueError("name needs a name")
            c["name"] = name
            save(card_path(c["number"]), json.dumps(c, ensure_ascii=False, indent=1).encode())
            return {"ok": True, "sentence": f'Window {c["number"]} is now called "{name}".'}
    raise ValueError("action is keep, list, look, compare or name")


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--see":
        see(int(sys.argv[2]))
        return 0
    try:
        request = json.loads(sys.stdin.read(8192) or "{}")
        if not isinstance(request, dict):
            raise ValueError("expected a JSON object")
        result = act(request)
    except (OSError, ValueError, TypeError) as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
