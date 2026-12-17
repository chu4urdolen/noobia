#!/usr/bin/env python3
"""Draw Iris's starter pictures: her mascot's face (a screen with a camera lens for an ear) in fifteen moods.

128x128, black and white, for her OLED. They are proposals: Iris keeps, changes or rejects each one.
Needs Pillow:  common/runtime/forge-venv/bin/python iris/pictures/draw_pictures.py OUTPUT_DIR
Writes NAME.gif for each picture and sheet.png, all of them side by side.
"""

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

Z = 8          # draw large, then shrink: smoother edges
B, W = 0, 255
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


class Pic:
    def __init__(self):
        self.im = Image.new("L", (128 * Z, 128 * Z), W)
        self.d = ImageDraw.Draw(self.im)

    def s(self, pts):
        return [p * Z for p in pts]

    def line(self, *pts, w=3):
        self.d.line(self.s(pts), fill=B, width=w * Z, joint="curve")
        for x, y in (pts[:2], pts[-2:]):
            r = w / 2
            self.d.ellipse(self.s((x - r, y - r, x + r, y + r)), fill=B)

    def oval(self, x, y, rx, ry=None, fill=None, w=3):
        ry = ry or rx
        self.d.ellipse(self.s((x - rx, y - ry, x + rx, y + ry)), fill=fill, outline=B, width=w * Z)

    def arc(self, x, y, rx, ry, a, b, w=3):
        self.d.arc(self.s((x - rx, y - ry, x + rx, y + ry)), a, b, fill=B, width=w * Z)

    def poly(self, *pts, fill=B, w=3):
        self.d.polygon(self.s(pts), fill=fill)
        self.d.line(self.s(pts + pts[:2]), fill=B, width=w * Z, joint="curve")

    def text(self, x, y, t, size):
        self.d.text((x * Z, y * Z), t, fill=B, font=ImageFont.truetype(FONT, size * Z), anchor="mm")

    def head(self):
        self.oval(110, 70, 13, 21, fill=W)                    # lens
        self.oval(112, 70, 7, 13, fill=B)
        self.oval(114, 64, 2, 3, fill=W, w=1)
        self.d.rounded_rectangle(self.s((8, 34, 102, 108)), 14 * Z, fill=W, outline=B, width=3 * Z)
        self.d.rounded_rectangle(self.s((16, 42, 94, 100)), 9 * Z, fill=W, outline=B, width=2 * Z)
        for x in (34, 76):                                    # feet
            self.d.rounded_rectangle(self.s((x - 11, 108, x + 11, 120)), 4 * Z, fill=W, outline=B, width=3 * Z)

    def eyes(self, dx=0, dy=0, r=6):
        for x in (38, 72):
            self.oval(x + dx, 64 + dy, r, r * 1.3, fill=B)
            self.oval(x + dx + r * .3, 64 + dy - r * .5, r * .33, fill=W, w=1)

    def smile(self, rx=9, ry=8):
        self.arc(55, 79, rx, ry, 15, 165)

    def save(self, path):
        self.im.resize((128, 128), Image.LANCZOS).point(lambda v: 255 if v > 140 else 0).convert("1").save(path)


def heart(p, x, y, s):
    pts = []
    for i in range(120):
        t = i * math.pi / 60
        pts += [x + s * math.sin(t) ** 3,
                y - s / 16 * (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))]
    p.d.polygon(p.s(pts), fill=B)


def happy(p):
    p.head()
    for x in (38, 72):
        p.arc(x, 68, 8, 9, 190, 350, w=4)
    p.d.chord(p.s((43, 70, 67, 94)), 0, 180, fill=B)
    for x, y, x2, y2 in ((55, 24, 55, 12), (30, 26, 23, 16), (80, 26, 87, 16)):
        p.line(x, y, x2, y2)


def curious(p):
    p.head(); p.eyes(dx=4, dy=-3, r=7)
    p.line(30, 50, 44, 50); p.line(66, 48, 82, 45)
    p.oval(57, 86, 4, fill=W)
    p.text(66, 17, "?", 28)


def sleepy(p):
    p.head()
    for x in (38, 72):
        p.arc(x, 60, 8, 8, 20, 160, w=3)
    p.oval(55, 84, 4, 5, fill=B)
    p.text(66, 25, "z", 15); p.text(82, 18, "z", 20); p.text(102, 12, "Z", 24)


def surprised(p):
    p.head()
    for x in (38, 72):
        p.oval(x, 62, 10, 11, fill=W); p.oval(x, 62, 4, fill=B)
    p.oval(55, 87, 6, 8, fill=B)
    p.text(55, 17, "!", 28)


def thinking(p):
    p.head(); p.eyes(dx=3, dy=-6)
    p.line(48, 86, 64, 83)
    p.oval(72, 27, 3, fill=W, w=2); p.oval(81, 20, 4, fill=W, w=2)
    p.d.rounded_rectangle(p.s((88, 2, 126, 22)), 9 * Z, fill=W, outline=B, width=2 * Z)
    for x in (98, 107, 116):
        p.oval(x, 12, 2, fill=B, w=1)


def magnifier(p, x, y, r):
    p.line(x + r * .7, y + r * .7, x + r * 1.75, y + r * 1.75, w=7)
    p.oval(x, y, r, fill=W, w=4)


def case_open(p):
    p.poly(10, 30, 10, 112, 112, 112, 112, 40, 58, 40, 50, 30, fill=W)
    p.text(40, 60, "CASE", 17)
    p.line(22, 76, 58, 76, w=2); p.line(22, 86, 54, 86, w=2); p.line(22, 96, 60, 96, w=2)
    magnifier(p, 84, 76, 20); p.text(84, 77, "?", 26)


def case_solved(p):
    p.poly(10, 30, 10, 112, 112, 112, 112, 40, 58, 40, 50, 30, fill=W)
    p.text(40, 60, "CASE", 17)
    p.line(22, 76, 50, 76, w=2); p.line(22, 86, 50, 86, w=2); p.line(22, 96, 50, 96, w=2)
    p.oval(85, 84, 23, fill=W, w=4); p.line(74, 85, 82, 94, 97, 74, w=6)


def i_was_wrong(p):
    p.head(); p.eyes(dy=4, r=5)
    p.line(29, 55, 43, 50); p.line(81, 55, 67, 50)
    p.arc(55, 93, 8, 7, 200, 340)
    p.d.polygon(p.s((112, 22, 106, 35, 118, 35)), fill=B); p.oval(112, 36, 5, fill=B)
    p.text(55, 18, "OOPS", 20)


def alert(p):
    p.poly(64, 8, 10, 112, 118, 112, fill=W, w=5)
    p.poly(58, 42, 70, 42, 67, 80, 61, 80); p.oval(64, 95, 6, fill=B)


def listening(p):
    p.head(); p.eyes(dx=-3); p.smile(6, 5)
    p.oval(46, 16, 3, fill=B)
    for i, r in enumerate((10, 18, 26)):
        p.arc(48, 16, r, r * .75, 310, 50)


def good_night(p):
    p.oval(58, 62, 44, fill=B); p.d.ellipse(p.s((34, 8, 110, 84)), fill=W)
    for x, y, r in ((82, 36, 9), (106, 62, 6), (60, 22, 5)):
        p.poly(x, y - r, x + r * .28, y - r * .28, x + r, y, x + r * .28, y + r * .28, x, y + r,
               x - r * .28, y + r * .28, x - r, y, x - r * .28, y - r * .28, w=1)
    p.text(64, 118, "good night", 15)


def heart_pic(p):
    heart(p, 64, 60, 54)
    for x in (48, 80):
        p.d.ellipse(p.s((x - 5, 50, x + 5, 64)), fill=W)
    p.d.arc(p.s((54, 62, 74, 80)), 15, 165, fill=W, width=3 * Z)


def daydreaming(p):
    p.head()
    for x in (38, 72):                                    # half-closed eyes, looking away
        p.oval(x, 66, 8, fill=W); p.d.rectangle(p.s((x - 10, 55, x + 10, 64)), fill=W)
        p.line(x - 9, 64, x + 9, 64); p.oval(x + 3, 69, 3, fill=B, w=1)
    p.line(48, 86, 62, 86)
    p.oval(88, 28, 2, fill=W, w=2)
    for x, y, rad in ((58, 16, 9), (70, 11, 10), (82, 16, 8)):    # a cloud, outline first
        p.oval(x, y, rad, fill=B, w=1)
    p.d.rectangle(p.s((55, 15, 85, 25)), fill=B)
    for x, y, rad in ((58, 16, 7), (70, 11, 8), (82, 16, 6)):
        p.d.ellipse(p.s((x - rad, y - rad, x + rad, y + rad)), fill=W)
    p.d.rectangle(p.s((57, 14, 83, 23)), fill=W)


def proud(p):
    p.head()
    for x in (38, 72):
        p.arc(x, 66, 8, 7, 190, 350, w=4)
    p.arc(55, 74, 15, 13, 20, 160, w=4)
    star = []
    for i in range(10):
        a, rad = -math.pi / 2 + i * math.pi / 5, 15 if i % 2 == 0 else 6.5
        star += [55 + rad * math.cos(a), 18 + rad * math.sin(a)]
    p.poly(*star, w=1)
    for x, y, x2, y2 in ((32, 18, 25, 18), (78, 18, 85, 18)):
        p.line(x, y, x2, y2)


def confused(p):
    p.head()
    p.oval(38, 64, 10, fill=W); p.oval(38, 64, 4, fill=B)
    p.oval(72, 65, 5, 6, fill=B)
    p.line(29, 49, 45, 49); p.line(65, 54, 80, 50)
    p.line(43, 86, 49, 82, 55, 87, 61, 82, 67, 86)
    p.text(42, 18, "?", 22); p.text(60, 14, "!", 18); p.text(76, 19, "?", 22)


PICTURES = {"happy": happy, "curious": curious, "sleepy": sleepy, "surprised": surprised, "thinking": thinking,
            "case_open": case_open, "case_solved": case_solved, "i_was_wrong": i_was_wrong, "alert": alert,
            "listening": listening, "good_night": good_night, "heart": heart_pic,
            "daydreaming": daydreaming, "proud": proud, "confused": confused}


def main():
    out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
    cell = 290
    sheet = Image.new("L", (5 * cell + 10, 3 * (cell + 24) + 10), 200)
    for i, (name, draw) in enumerate(PICTURES.items()):
        p = Pic(); draw(p); p.save(out / f"{name}.gif")
        big = Image.open(out / f"{name}.gif").convert("L").resize((280, 280), Image.NEAREST)
        x, y = 10 + i % 5 * cell, 10 + i // 5 * (cell + 24)
        sheet.paste(big, (x, y))
        ImageDraw.Draw(sheet).text((x + 140, y + 292), name, fill=0, font=ImageFont.truetype(FONT, 17), anchor="mm")
    sheet.save(out / "sheet.png")
    print(f"{len(PICTURES)} pictures in {out}")


if __name__ == "__main__":
    main()
