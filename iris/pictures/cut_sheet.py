#!/usr/bin/env python3
"""Cut Rose's sheet (4 x 3 pictures) into 128x128 black and white GIFs for Iris's OLED, plus sheet.png to look at.

  common/runtime/forge-venv/bin/python iris/pictures/cut_sheet.py
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
NAMES = ["happy", "curious", "sleepy", "surprised", "thinking", "case_open", "case_solved", "i_was_wrong",
         "alert", "listening", "good_night", "heart"]
SIZE, MARGIN = 128, 2

src = Image.open(HERE / "rose-sheet-original.png").convert("L")
dark = src.point(lambda v: 255 if v < 128 else 0)
w, h = src.width / 4, src.height / 3
cells = []
for i in range(12):
    box = tuple(round(v) for v in (i % 4 * w, i // 4 * h, (i % 4 + 1) * w, (i // 4 + 1) * h))
    ink = dark.crop(box).getbbox()
    cells.append((box[0] + ink[0], box[1] + ink[1], box[0] + ink[2], box[1] + ink[3]))
scale = (SIZE - 2 * MARGIN) / max(max(c[2] - c[0], c[3] - c[1]) for c in cells)   # one scale: she never changes size
sheet = Image.new("L", (4 * 270 + 10, 3 * 294 + 10), 200)
for i, (name, c) in enumerate(zip(NAMES, cells)):
    part = src.crop(c)
    part = part.resize((round(part.width * scale), round(part.height * scale)), Image.BOX)
    pic = Image.new("L", (SIZE, SIZE), 255)
    robot = name not in ("case_open", "case_solved", "alert", "good_night", "heart")
    y = SIZE - MARGIN - part.height if robot else (SIZE - part.height) // 2     # the robot always stands on one line
    pic.paste(part, ((SIZE - part.width) // 2, y))
    pic = pic.point(lambda v: 255 if v > 128 else 0).convert("1")
    pic.save(HERE / f"{name}.gif")
    x0, y0 = 10 + i % 4 * 270, 10 + i // 4 * 294
    sheet.paste(pic.convert("L").resize((256, 256), Image.NEAREST), (x0, y0))
    ImageDraw.Draw(sheet).text((x0 + 128, y0 + 270), name, fill=0, anchor="mm",
                               font=ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 16))
    print(name, c, part.size)
sheet.save(HERE / "sheet.png")
