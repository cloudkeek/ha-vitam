"""vitam icon: rounded tile with a 5x5 LED grid showing a small house.

Usage: python scripts/make_icon.py custom_components/vitam/brand
"""

import sys

from PIL import Image, ImageDraw

HOUSE = ["..X..", ".XXX.", "XXXXX", ".X.X.", ".X.X."]
BG = (31, 41, 55, 255)  # dark slate
OFF = (55, 65, 81, 255)  # unlit LED
ON = (255, 138, 31, 255)  # warm orange


def render(size: int, ss: int = 4) -> Image.Image:
    s = size * ss
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=BG)
    margin, n = s * 0.17, 5
    cell = (s - 2 * margin) / n
    r = cell * 0.34
    for y, row in enumerate(HOUSE):
        for x, c in enumerate(row):
            cx, cy = margin + (x + 0.5) * cell, margin + (y + 0.5) * cell
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=ON if c == "X" else OFF)
    return img.resize((size, size), Image.LANCZOS)


out = sys.argv[1]
render(256).save(f"{out}/icon.png")
render(512).save(f"{out}/icon@2x.png")
