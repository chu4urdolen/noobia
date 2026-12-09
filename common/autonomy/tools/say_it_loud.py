#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Say it loud: show a message, or one of your windows (photos), on your own phone screen for people near you to see. The screen lights up and shows it on HOME in a framed square for some seconds (default 30). Short messages are shown in big letters, longer ones smaller (up to 240 characters; Latin and Cyrillic letters). Actions: text (show your words; optional title above them), window (show a photo you kept in my_windows, by its number), hide (take it off the screen now). The answer tells you exactly which lines are on the screen.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["text","window","hide"]},"text":{"type":"string","maxLength":240,"description":"For text: your message. A new line starts where you write \\n."},"title":{"type":"string","maxLength":36,"description":"Optional: a short title shown above the picture."},"number":{"type":"integer","description":"For window: the window's number from my_windows."},"seconds":{"type":"integer","description":"How long to show it, 5 to 60 seconds. Default 30."}},"required":["action"],"additionalProperties":false},"timeout":15}
"""Drop-in: a Noob shows words or a kept photo on her own screen (Lynx named it, 2026-12-09).

It uses the HOME popup Lynx's display already has for her sketchbook
(/run/lynx/sketchbook_popup.ppm + .meta: a 200x200 P6 picture and
"expires-epoch\ntitle"); the display lights up when the picture changes. Text
is drawn with Terminus 16 (SIL Open Font License 1.1, Dimitar Zhekov), the
Latin and Cyrillic glyphs embedded below, at the biggest size that fits.
Nothing is stored except the popup files in RAM.
"""

import base64
import json
import os
from pathlib import Path
import sys
import time
import zlib

SIZE = 200
MARGIN = 6
MAX_TEXT = 240
GLYPH_W, GLYPH_H = 8, 16
CHARS = ' !"#$%&\'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~АБВГДЕЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯабвгдежзийклмнопрстуфхцчшщъыьэюяЁёЀѐ°€…–—“”„‘’«»•'
FONT = zlib.decompress(base64.b64decode(
    "eNp9VrFqG0EQlZcjiGDEcdUVwgixhYsUKkVYlGM5jBAhGOM6CJMiZUoVyzqoDCrMkSpFChcp/BWp8kGqUgST2d252dmV5JFs3dzMzc7Mm7e3g0EuZRD49aqUMrXDDeu/Et1N9/Bgqqoz4YlP3z8Py3Ly5uZ98K+lrGertm3f9uHTeMNy4qUcBh0uvJSTuGRta5mkaPIo7mZ8YGAHR+oKv0UxdPlNmiboSuur1c2d1grzqS9DAguyiwKyaWzUx0KQv3j1uppqK4TApZumMaD19jGsZLQmf/AMKZQUTytm99cLcJqnqbOKUcd6fXLQtYJXzxrgbc4nxof1B0Pst9n+fHx8/PXjq2XrW/cP7XDl8zdkhwobynfTai/tJta/cR420xv2/IdYLy2H681xAEusf1R4aVvUdbu8Xq+vly36N73gets/T123dULx725WVxRfaRQV69Mmyc/LSglmj+spSF8x/J/7fMtYD4/vr4EtdY35Oem6pz+Un7NJ2ee33bbtJYvn5sWh19c3n6DM+/qBO8CZAvGfD1GCvbxsB6cEIvasS0SJhZtB6q9vQY8/tqCh+Rfem/xDCwF1tI88W0vOe/QXQvH4moZ7xvGHus75CLil2+UXwmOWzQvIv84L6Ul8glhldkMjQPkhpT+u2fw6u58AQ/tlqG9Edp31QweMSXf4d51hdllLlp/m/XE48f3nHJaauPXOk/2a+jsD6AuH/ywCetft0uI5vzN8c75bIhg+36I8b4/yHSq7nd/G/uf7pe73Wx229lQ/5PeomgbRJ/md7B85vy0R8iTfk/3sKJ/dLKAd3ndeTHmcv7Tcu7Oz5HlB/QliM/0++P/O8IBC99+c7I/zUWkhLtj7Zudi7eFvx4Z54d5Rx/mtDvlt/ARE3Tbp/CuOf853X5KfADZyMAGMbwk/ZH3IF85vkAuOP44A4R/i2Zf4bTP+53xP9rM4Aqf4iBNgypf5i/gHPW4mBLnN9HvyX08U1KvYfrGP+PsR2ED/N7y/F7y/Oz8AO77fLhB/OLX1hLX9eY7jB++DzA53OL7uOJe+LcbT5i98puP0NsP/8Dz2TFdVdr6sKnn8ZSXlMhwX05MfnKQOXCu5fFjKinSnwK3oUCuFRfwH4wRzEg=="))
INK, PAPER = (0x22, 0x22, 0x3B), (0xFF, 0xFA, 0xF0)


def display_dir() -> Path:
    return Path(os.environ.get("NOOBIA_SKETCHBOOK_DISPLAY_DIR", "/run/lynx"))


def windows_dir() -> Path:
    return Path(os.environ.get("NOOBIA_WINDOWS_DIR", "/var/lib/noobia/my_windows"))


def glyph(ch: str) -> bytes:
    i = CHARS.find(ch)
    if i < 0:
        i = CHARS.find("?")
    return FONT[i * GLYPH_H:(i + 1) * GLYPH_H]


def clean(text: str) -> str:
    return "".join(ch if ch in CHARS or ch == "\n" else "?" for ch in text)


def wrap(text: str, cols: int) -> list[str] | None:
    """Word-wrap into lines of at most cols characters (None: a word is too long)."""
    lines = []
    for para in text.split("\n"):
        line = ""
        for word in para.split():
            if len(word) > cols:
                return None
            if not line:
                line = word
            elif len(line) + 1 + len(word) <= cols:
                line += " " + word
            else:
                lines.append(line)
                line = word
        lines.append(line)
    while lines and not lines[-1]:
        lines.pop()
    return lines


def layout(text: str) -> tuple[int, list[str]]:
    """The biggest scale (3, 2, then 1) at which the whole text fits."""
    for scale in (3, 2, 1):
        cols = (SIZE - 2 * MARGIN) // (GLYPH_W * scale)
        rows = (SIZE - 2 * MARGIN) // (GLYPH_H * scale)
        lines = wrap(text, cols)
        if lines is not None and len(lines) <= rows:
            return scale, lines
    cols = (SIZE - 2 * MARGIN) // GLYPH_W
    hard = [text.replace("\n", " ")[i:i + cols] for i in range(0, len(text), cols)]
    return 1, hard[:(SIZE - 2 * MARGIN) // GLYPH_H]


def text_ppm(lines: list[str], scale: int) -> bytes:
    buf = bytearray(bytes(PAPER) * (SIZE * SIZE))
    ink = bytes(INK)
    lh = GLYPH_H * scale
    top = (SIZE - lh * len(lines)) // 2
    for r, line in enumerate(lines):
        left = (SIZE - len(line) * GLYPH_W * scale) // 2
        for c, ch in enumerate(line):
            g = glyph(ch)
            for gy in range(GLYPH_H):
                bits = g[gy]
                if not bits:
                    continue
                for gx in range(GLYPH_W):
                    if bits & (0x80 >> gx):
                        x0 = left + (c * GLYPH_W + gx) * scale
                        y0 = top + r * lh + gy * scale
                        for yy in range(y0, y0 + scale):
                            base = (yy * SIZE + x0) * 3
                            buf[base:base + 3 * scale] = ink * scale
    return f"P6\n{SIZE} {SIZE}\n255\n".encode() + bytes(buf)


def read_ppm(path: Path) -> tuple[int, int, bytes]:
    data = path.read_bytes()
    parts, i = [], 0
    while len(parts) < 4:                       # P6 w h max, single spaces/newlines, no comments
        j = i
        while data[j:j + 1].isspace():
            j += 1
        k = j
        while not data[k:k + 1].isspace():
            k += 1
        parts.append(data[j:k])
        i = k
    w, h = int(parts[1]), int(parts[2])
    pix = data[i + 1:i + 1 + w * h * 3]
    if parts[0] != b"P6" or len(pix) != w * h * 3:
        raise ValueError(f"{path.name} is not a picture I can show")
    return w, h, pix


def fit_ppm(w: int, h: int, pix: bytes) -> bytes:
    """Scale a picture (nearest neighbour) into the 200x200 square, letterboxed on dark."""
    buf = bytearray(b"\x10\x10\x18" * (SIZE * SIZE))
    s = min(SIZE / w, SIZE / h)
    nw, nh = max(1, int(w * s)), max(1, int(h * s))
    ox, oy = (SIZE - nw) // 2, (SIZE - nh) // 2
    for y in range(nh):
        sy = min(h - 1, int(y / s))
        for x in range(nw):
            sx = min(w - 1, int(x / s))
            si = (sy * w + sx) * 3
            di = ((oy + y) * SIZE + ox + x) * 3
            buf[di:di + 3] = pix[si:si + 3]
    return f"P6\n{SIZE} {SIZE}\n255\n".encode() + bytes(buf)


def save(path: Path, data: bytes) -> None:
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_bytes(data)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def publish(ppm: bytes, title: str, seconds: int) -> None:
    ddir = display_dir()
    if not ddir.is_dir():
        raise ValueError(f"no screen here ({ddir} is missing)")
    title = "".join(ch if 32 <= ord(ch) < 127 else " " for ch in title)
    title = " ".join(title.split())[:36] or " "
    save(ddir / "sketchbook_popup.ppm", ppm)
    save(ddir / "sketchbook_popup.meta", f"{int(time.time()) + seconds}\n{title}\n".encode())


def act(req: dict) -> dict:
    action = req.get("action")
    seconds = req.get("seconds", 30)
    if isinstance(seconds, bool) or not isinstance(seconds, int) or not 5 <= seconds <= 60:
        raise ValueError("seconds must be a whole number from 5 to 60")
    title = str(req.get("title") or "")
    if action == "text":
        text = str(req.get("text") or "").strip()
        if not text:
            raise ValueError("text needs your words")
        if len(text) > MAX_TEXT:
            raise ValueError(f"keep it under {MAX_TEXT} characters")
        shown = clean(text)
        scale, lines = layout(shown)
        publish(text_ppm(lines, scale), title or "Lynx says", seconds)
        note = " Some letters I can't draw became '?'." if shown != text else ""
        size = {3: "big", 2: "medium", 1: "small"}[scale]
        return {"ok": True, "on_screen": lines, "size": size, "seconds": seconds,
                "sentence": f"Your screen shows for {seconds} s, in {size} letters: " + " / ".join(lines) + note}
    if action == "window":
        number = req.get("number")
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise ValueError("window needs the number of one of your windows (see my_windows)")
        path = windows_dir() / f"{number:04d}.ppm"
        meta_path = windows_dir() / f"{number:04d}.json"
        if not path.is_file():
            raise ValueError(f"there is no window {number}; my_windows action 'list' shows them")
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        w, h, pix = read_ppm(path)
        publish(fit_ppm(w, h, pix), title or meta.get("name") or f"Window {number}", seconds)
        what = meta.get("caption") or meta.get("you_see") or "your photo"
        return {"ok": True, "window": number, "seconds": seconds,
                "sentence": f"Your screen shows window {number} for {seconds} s: {what}"}
    if action == "hide":
        meta = display_dir() / "sketchbook_popup.meta"
        if meta.exists():
            save(meta, b"0\n \n")
        return {"ok": True, "sentence": "Your screen is back to normal."}
    raise ValueError("action is text, window or hide")


def main() -> int:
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
