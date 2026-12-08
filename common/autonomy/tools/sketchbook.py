#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Your sketchbook: draw your own pictures with shapes and lines. The page is 100 wide and 100 high; [0,0] is the top left corner, [50,50] the middle. Later shapes cover earlier ones. IMPORTANT: Always call action='finish' with a title when a picture is done (or BEFORE starting a new subject) so it saves to your book and gives you a fresh blank page — otherwise new shapes draw on top of the old picture! When you draw, finish, or show a picture, it pops up in a square on your phone screen for 30 seconds. Actions: draw (add shapes and preview on screen), look (see the page as text + numbered shape list), undo (remove last shapes or one by number), colors (see or choose up to 6 named colors), finish (title & save to your book, show on screen 30s, open a blank page), book (list finished pages), show (display a finished page by number — or open page with no number — on your screen for 30s), hide (hide a finished page from others).","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["draw","look","undo","colors","finish","book","show","hide"]},"shapes":{"type":"array","maxItems":40,"description":"For draw. Examples: {\"shape\":\"circle\",\"at\":[50,45],\"size\":30,\"color\":\"rose\",\"fill\":true} | {\"shape\":\"ellipse\",\"at\":[40,40],\"size\":[8,5],\"color\":\"ink\"} | {\"shape\":\"curve\",\"points\":[[38,60],[50,67],[62,60]],\"color\":\"ink\",\"width\":2}","items":{"type":"object","properties":{"shape":{"type":"string","enum":["line","curve","polygon","circle","ellipse","box"]},"points":{"type":"array","items":{"type":"array","items":{"type":"number"}},"description":"line, curve, polygon: [x,y] points in order. A curve bends smoothly through them."},"at":{"type":"array","items":{"type":"number"},"description":"circle, ellipse, box: the middle, [x,y]."},"size":{"description":"circle: how wide. ellipse, box: [width,height].","anyOf":[{"type":"number"},{"type":"array","items":{"type":"number"}}]},"color":{"type":"string","description":"One of your color names."},"fill":{"type":"boolean","description":"Fill it with the color, or only draw the edge (default)."},"width":{"type":"number","description":"How thick the line is, 0.3 to 20. Default 1."}},"required":["shape","color"],"additionalProperties":false}},"colors":{"type":"object","additionalProperties":{"type":"string"},"description":"For colors: your names and their codes, like {\"ink\":\"#222233\",\"rose\":\"#e0607e\"}. Replaces the set for this page and later ones."},"paper":{"type":"string","description":"For colors: the paper color, like #fffaf0."},"number":{"type":"integer","description":"undo: a shape's number from look. show, hide, look: a finished page's number from book (omit on show to display your current open page)."},"count":{"type":"integer","description":"undo: how many of the last shapes to remove. Default 1."},"title":{"type":"string","description":"For finish: the picture's name."},"show":{"type":"boolean","description":"For finish: let others see it. Default false; you can change it later."}},"required":["action"],"additionalProperties":false},"timeout":20}
"""Drop-in sketchbook: a Noob draws with shapes and lines; pages are kept as shapes and as SVG.

Plain Python, no image library. Everything lives in $NOOBIA_SKETCHBOOK_DIR
(default /var/lib/noobia/sketchbook): page.json is the open page, book/NNN.json and
book/NNN.svg the finished ones, shown/NNN.svg the ones the artist lets others see.
Viewers read shown/ only.
"""

import fcntl
import json
import math
import os
from pathlib import Path
import re
import sys
import time

COLORS = {"ink": "#22223b", "sky": "#4a90d9", "leaf": "#4caf6d", "sun": "#f4b942", "rose": "#e0607e", "earth": "#8d5b4c"}
PAPER = "#fffaf0"
MAX_SHAPES, MAX_POINTS, MAX_COLORS = 300, 60, 6
COLS, ROWS = 50, 25                      # text picture; a character is about twice as high as wide
POPUP_SIZE = 200                         # 200x200 RGB PPM scaled 2x on Lynx's HOME screen
POPUP_DURATION_S = 30
HEX = re.compile(r"#[0-9a-fA-F]{6}")
NAME = re.compile(r"[a-z][a-z0-9 _-]{0,19}")


def root() -> Path:
    return Path(os.environ.get("NOOBIA_SKETCHBOOK_DIR", "/var/lib/noobia/sketchbook"))


def display_dir() -> Path:
    return Path(os.environ.get("NOOBIA_SKETCHBOOK_DISPLAY_DIR", "/run/lynx"))


def save_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_bytes(data)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def save(path: Path, text: str) -> None:
    save_bytes(path, text.encode("utf-8"))


def number(value, low: float, high: float, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{what} must be a number")
    if not low <= value <= high:
        raise ValueError(f"{what} must be from {low:g} to {high:g}, not {value:g}")
    return round(float(value), 2)


def point(value, what: str) -> list[float]:
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError(f"{what} must be [x,y]")
    return [number(v, -50, 150, what) for v in value]     # a shape may hang over the edge


def clean(raw, colors: dict) -> dict:
    """One shape as we keep it, or a ValueError that says what to change."""
    if not isinstance(raw, dict):
        raise ValueError("a shape must be an object")
    kind, color = raw.get("shape"), str(raw.get("color", "")).strip().lower()
    if color not in colors:
        raise ValueError(f"no color called {color!r}; yours are {', '.join(colors)}")
    out = {"shape": kind, "color": color, "fill": raw.get("fill") is True,
           "width": number(raw.get("width", 1), 0.3, 20, "width")}
    if kind in ("line", "curve", "polygon"):
        points, least = raw.get("points"), 3 if kind == "polygon" else 2
        if not isinstance(points, list) or not least <= len(points) <= MAX_POINTS:
            raise ValueError(f"a {kind} needs {least} to {MAX_POINTS} points")
        out["points"] = [point(p, "each point") for p in points]
        if kind != "polygon":
            out["fill"] = False
    elif kind in ("circle", "ellipse", "box"):
        out["at"] = point(raw.get("at"), "at")
        size = raw.get("size")
        if not isinstance(size, list):
            size = [size, size]
        if len(size) != 2:
            raise ValueError("size must be a number or [width,height]")
        out["size"] = [number(v, 0.3, 200, "size") for v in size]
    else:
        raise ValueError("shape must be line, curve, polygon, circle, ellipse or box")
    return out


def outline(s: dict) -> tuple[list, bool]:
    """(points, closed): every shape as a list of points, for both pictures."""
    if s["shape"] in ("line", "polygon"):
        return s["points"], s["shape"] == "polygon"
    if s["shape"] == "curve":                              # Catmull-Rom: passes through each point
        p, out = s["points"], []
        for i in range(len(p) - 1):
            a, b, c, d = p[max(i - 1, 0)], p[i], p[i + 1], p[min(i + 2, len(p) - 1)]
            for step in range(8):
                t = step / 8
                out.append([0.5 * (2 * b[k] + (c[k] - a[k]) * t + (2 * a[k] - 5 * b[k] + 4 * c[k] - d[k]) * t * t
                                   + (3 * b[k] - a[k] - 3 * c[k] + d[k]) * t ** 3) for k in (0, 1)])
        return out + [p[-1]], False
    (x, y), (w, h) = s["at"], s["size"]
    if s["shape"] == "box":
        return [[x - w / 2, y - h / 2], [x + w / 2, y - h / 2], [x + w / 2, y + h / 2], [x - w / 2, y + h / 2]], True
    return [[x + w / 2 * math.cos(a * math.pi / 24), y + h / 2 * math.sin(a * math.pi / 24)] for a in range(48)], True


def svg(page: dict) -> str:
    rows = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="800" height="800">',
            f'<rect width="100" height="100" fill="{page["paper"]}"/>',
            '<g stroke-linecap="round" stroke-linejoin="round">']
    for s in page["shapes"]:
        color = page["colors"][s["color"]]
        paint = f'fill="{color if s["fill"] else "none"}" stroke="{color}" stroke-width="{s["width"]:g}"'
        if s["shape"] in ("circle", "ellipse"):
            (x, y), (w, h) = s["at"], s["size"]
            rows.append(f'<ellipse cx="{x:g}" cy="{y:g}" rx="{w / 2:g}" ry="{h / 2:g}" {paint}/>')
        else:
            points, closed = outline(s)
            text = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
            rows.append(f'<{"polygon" if closed else "polyline"} points="{text}" {paint}/>')
    return "\n".join(rows + ["</g>", "</svg>", ""])


def cells(s: dict):
    """The (row, column) cells of the text picture that a shape covers."""
    points, closed = outline(s)
    cw, ch = 100 / COLS, 100 / ROWS
    # Work in cells, with cell middles on whole numbers.
    pts = [(x / cw - 0.5, y / ch - 0.5) for x, y in points]
    rx, ry = max(0.5, s["width"] / 2 / cw), max(0.5, s["width"] / 2 / ch)
    edges = list(zip(pts, pts[1:] + pts[:1] if closed else pts[1:]))
    for (ax, ay), (bx, by) in edges:
        dx, dy = (bx - ax) / rx, (by - ay) / ry
        length = dx * dx + dy * dy
        for r in range(max(0, math.ceil(min(ay, by) - ry)), min(ROWS, math.floor(max(ay, by) + ry) + 1)):
            for c in range(max(0, math.ceil(min(ax, bx) - rx)), min(COLS, math.floor(max(ax, bx) + rx) + 1)):
                px, py = (c - ax) / rx, (r - ay) / ry
                t = max(0.0, min(1.0, (px * dx + py * dy) / length)) if length else 0.0
                if (px - t * dx) ** 2 + (py - t * dy) ** 2 <= 1.0001:
                    yield r, c
    if s["fill"]:
        for r in range(ROWS):
            cross = sorted((bx - ax) * (r - ay) / (by - ay) + ax for (ax, ay), (bx, by) in edges if (ay > r) != (by > r))
            for left, right in zip(cross[::2], cross[1::2]):
                for c in range(max(0, math.ceil(left)), min(COLS, math.floor(right) + 1)):
                    yield r, c


def letters(colors: dict) -> dict:
    """One different letter for each color, its first one when free."""
    out: dict = {}
    for name in colors:
        out[name] = next(c for c in name.upper() + "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if c.isalpha() and c not in out.values())
    return out


def picture(page: dict) -> str:
    grid, mark = [["."] * COLS for _ in range(ROWS)], letters(page["colors"])
    for s in page["shapes"]:
        for r, c in cells(s):
            grid[r][c] = mark[s["color"]]
    return "\n".join("".join(row) for row in grid)


def describe(s: dict) -> str:
    where = " ".join(f"{x:g},{y:g}" for x, y in s["points"][:4]) + (" ..." if len(s["points"]) > 4 else "") \
        if "points" in s else f"at {s['at'][0]:g},{s['at'][1]:g} size {s['size'][0]:g}x{s['size'][1]:g}"
    return f"{s['color']} {'filled ' if s['fill'] else ''}{s['shape']} {where}"


def new_page(colors=None, paper=PAPER) -> dict:
    return {"colors": dict(colors or COLORS), "paper": paper, "shapes": []}


def open_page() -> dict:
    try:
        return json.loads((root() / "page.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return new_page()


def keep(page: dict) -> None:
    save(root() / "page.json", json.dumps(page, ensure_ascii=False))


def finished(num) -> tuple[Path, dict]:
    path = root() / "book" / f"{num:03d}.json" if isinstance(num, int) and not isinstance(num, bool) and num > 0 else None
    if path is None or not path.is_file():
        raise ValueError("no finished page with that number; use book to see them")
    return path, json.loads(path.read_text(encoding="utf-8"))


def _hex_rgb(code: str) -> bytes:
    c = str(code or "#22223b").lstrip("#")
    if len(c) != 6:
        return b"\x22\x22\x3b"
    return bytes((int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)))


def ppm_bytes(page: dict, size: int = POPUP_SIZE) -> bytes:
    """Render a sketchbook page into a binary P6 PPM (size x size, pure stdlib)."""
    bg = _hex_rgb(page.get("paper", PAPER))
    buf = bytearray(bg * (size * size))
    scale = size / 100.0
    row_bytes = size * 3
    colors = page.get("colors") or COLORS

    for s in page.get("shapes", []):
        rgb = _hex_rgb(colors.get(s["color"], "#22223b"))
        points, closed = outline(s)
        pts = [(x * scale, y * scale) for x, y in points]
        edges = list(zip(pts, pts[1:] + pts[:1] if closed else pts[1:]))

        if s.get("fill") and closed and edges:
            ys = [p[1] for p in pts]
            y0 = max(0, math.floor(min(ys)))
            y1 = min(size - 1, math.ceil(max(ys)))
            for y in range(y0, y1 + 1):
                py = y + 0.5
                cross = sorted(
                    ax + (bx - ax) * (py - ay) / (by - ay)
                    for (ax, ay), (bx, by) in edges
                    if (ay > py) != (by > py)
                )
                base = y * row_bytes
                for left, right in zip(cross[::2], cross[1::2]):
                    c0 = max(0, math.ceil(left - 0.5))
                    c1 = min(size - 1, math.floor(right - 0.5))
                    if c1 >= c0:
                        buf[base + c0 * 3 : base + (c1 + 1) * 3] = rgb * (c1 - c0 + 1)

        rad = max(0.75, (float(s.get("width", 1.0)) * scale) * 0.5)
        rad2 = rad * rad
        ri = math.ceil(rad)
        for (ax, ay), (bx, by) in edges:
            dx, dy = bx - ax, by - ay
            seg_len2 = dx * dx + dy * dy
            y0 = max(0, math.floor(min(ay, by) - ri))
            y1 = min(size - 1, math.ceil(max(ay, by) + ri))
            x0 = max(0, math.floor(min(ax, bx) - ri))
            x1 = min(size - 1, math.ceil(max(ax, bx) + ri))
            for y in range(y0, y1 + 1):
                py = y + 0.5
                base = y * row_bytes
                for x in range(x0, x1 + 1):
                    px = x + 0.5
                    if seg_len2 > 1e-9:
                        t = ((px - ax) * dx + (py - ay) * dy) / seg_len2
                        if t < 0.0:
                            t = 0.0
                        elif t > 1.0:
                            t = 1.0
                        ex, ey = px - (ax + t * dx), py - (ay + t * dy)
                    else:
                        ex, ey = px - ax, py - ay
                    if ex * ex + ey * ey <= rad2:
                        idx = base + x * 3
                        buf[idx : idx + 3] = rgb

    header = f"P6\n{size} {size}\n255\n".encode("ascii")
    return header + bytes(buf)


def publish_popup(page: dict, title: str, duration_s: int = POPUP_DURATION_S) -> bool:
    """Publish a 10-second picture popup for Lynx's HOME display (best-effort)."""
    ddir = display_dir()
    if not ddir.is_dir():
        return False
    clean_title = "".join(ch if 32 <= ord(ch) < 127 else " " for ch in str(title or "Sketch"))
    clean_title = " ".join(clean_title.split())[:36] or "Sketch"
    try:
        save_bytes(ddir / "sketchbook_popup.ppm", ppm_bytes(page, POPUP_SIZE))
        expires = int(time.time()) + max(1, int(duration_s))
        save(ddir / "sketchbook_popup.meta", f"{expires}\n{clean_title}\n")
        return True
    except OSError:
        return False


def view(page: dict) -> dict:
    return {"picture": picture(page), "letters": {v: k for k, v in letters(page["colors"]).items()},
            "shapes": [f"{i}. {describe(s)}" for i, s in enumerate(page["shapes"], 1)][-60:],
            "shape_count": len(page["shapes"])}


def act(req: dict) -> dict:
    action, page = req.get("action"), open_page()
    if action == "draw":
        shapes = req.get("shapes")
        if not isinstance(shapes, list) or not shapes:
            raise ValueError("draw needs shapes, a list with at least one shape")
        if len(page["shapes"]) + len(shapes) > MAX_SHAPES:
            raise ValueError(f"a page holds {MAX_SHAPES} shapes; this one has {len(page['shapes'])}")
        added, problems = [], []
        for i, raw in enumerate(shapes, 1):                # keep the good ones, explain the others
            try:
                added.append(clean(raw, page["colors"]))
            except ValueError as exc:
                problems.append(f"shape {i} was not drawn: {exc}")
        page["shapes"] += added
        keep(page)
        result = {"ok": bool(added), "drawn": len(added), **view(page)}
        if added and publish_popup(page, "Drawing..."):
            result["shown_on_screen_s"] = POPUP_DURATION_S
        return {**result, "problems": problems} if problems else result
    if action == "look":
        if req.get("number") is not None:
            _, old = finished(req["number"])
            return {"ok": True, "title": old["title"], **view(old)}
        return {"ok": True, **view(page)}
    if action == "undo":
        if not page["shapes"]:
            raise ValueError("the page is empty")
        if req.get("number") is not None:
            num = req["number"]
            if isinstance(num, bool) or not isinstance(num, int) or not 1 <= num <= len(page["shapes"]):
                raise ValueError("no shape with that number; use look to see them")
            gone = [page["shapes"].pop(num - 1)]
        else:
            count = int(number(req.get("count", 1), 1, MAX_SHAPES, "count"))
            gone, page["shapes"] = page["shapes"][-count:], page["shapes"][:-count]
        keep(page)
        return {"ok": True, "removed": [describe(s) for s in gone], **view(page)}
    if action == "colors":
        chosen, paper = req.get("colors"), req.get("paper")
        if chosen is not None:
            if not isinstance(chosen, dict) or not 1 <= len(chosen) <= MAX_COLORS:
                raise ValueError(f"choose 1 to {MAX_COLORS} colors")
            chosen = {str(k).strip().lower(): str(v).strip() for k, v in chosen.items()}
            for name, code in chosen.items():
                if not NAME.fullmatch(name) or not HEX.fullmatch(code):
                    raise ValueError(f"{name!r}: {code!r} does not work; use a short name and a code like #e0607e")
            used = {s["color"] for s in page["shapes"]} - set(chosen)
            if used:
                raise ValueError(f"this page already uses {', '.join(sorted(used))}; keep those names (the code may change) or finish the page first")
            page["colors"] = chosen
        if paper is not None:
            if not HEX.fullmatch(str(paper)):
                raise ValueError("paper must be a code like #fffaf0")
            page["paper"] = paper
        if chosen is not None or paper is not None:
            keep(page)
        return {"ok": True, "colors": page["colors"], "paper": page["paper"]}
    if action == "finish":
        title = " ".join(str(req.get("title") or "").split())[:80]
        if not title:
            raise ValueError("give the picture a title")
        if not page["shapes"]:
            raise ValueError("the page is empty; draw something first")
        num = max([int(p.stem) for p in (root() / "book").glob("[0-9]*.json")], default=0) + 1
        done = {**page, "title": title, "finished": time.strftime("%Y-%m-%d %H:%M"), "shown": req.get("show") is True}
        save(root() / "book" / f"{num:03d}.svg", svg(page))
        save(root() / "book" / f"{num:03d}.json", json.dumps(done, ensure_ascii=False))
        if done["shown"]:
            save(root() / "shown" / f"{num:03d}.svg", svg(page))
        shown_s = POPUP_DURATION_S if publish_popup(done, title) else 0
        keep(new_page(page["colors"], page["paper"]))
        res = {"ok": True, "page": num, "title": title, "others_can_see_it": done["shown"], "note": "A clean page is open."}
        if shown_s:
            res["shown_on_screen_s"] = shown_s
        return res
    if action == "book":
        pages = []
        for path in sorted((root() / "book").glob("[0-9]*.json"))[-50:]:
            p = json.loads(path.read_text(encoding="utf-8"))
            pages.append({"page": int(path.stem), "title": p["title"], "finished": p["finished"], "others_can_see_it": p["shown"]})
        return {"ok": True, "pages": pages, "open_page_shapes": len(page["shapes"])}
    if action in ("show", "hide"):
        if action == "show" and req.get("number") is None:
            if not page["shapes"]:
                raise ValueError("the open page is empty; pass a page number from book or draw something first")
            shown_s = POPUP_DURATION_S if publish_popup(page, "Current sketch") else 0
            res = {"ok": True, "open_page": True, "shape_count": len(page["shapes"])}
            if shown_s:
                res["shown_on_screen_s"] = shown_s
            return res
        path, old = finished(req.get("number"))
        old["shown"] = action == "show"
        target = root() / "shown" / f"{path.stem}.svg"
        if old["shown"]:
            save(target, svg(old))
        else:
            target.unlink(missing_ok=True)
        save(path, json.dumps(old, ensure_ascii=False))
        res = {"ok": True, "page": int(path.stem), "title": old["title"], "others_can_see_it": old["shown"]}
        if old["shown"] and publish_popup(old, old["title"]):
            res["shown_on_screen_s"] = POPUP_DURATION_S
        return res
    raise ValueError("action must be draw, look, undo, colors, finish, book, show or hide")


def main() -> int:
    try:
        request = json.loads(sys.stdin.read(200_000))
        if not isinstance(request, dict):
            raise ValueError("expected a JSON object")
        root().mkdir(parents=True, exist_ok=True, mode=0o755)
        with open(root() / ".lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            result = act(request)
    except (OSError, ValueError, TypeError) as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
