"""Packs the renders from render_warehouse.py into the images the site loads. Needs Pillow and NumPy.

    python blender/pack_warehouse.py RENDER_DIR

For each shape, wide and tall: the warehouse with every lamp off, with every lamp on, where the painted
checks are, and one sheet holding the light from each group of lamps, left to right then down.
"""
import glob
import os
import sys

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "src/scripts/scene/warehouse")
COLUMNS = {"wide": 4, "tall": 8}
LIFT = 2.6   # the dark picture is stored this much brighter, so it compresses cleanly. michelin.ts undoes it


def brighter(im, gain):
    a = np.asarray(im, dtype=np.float64) / 255
    a = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4) * gain
    a = np.clip(np.where(a <= 0.0031308, a * 12.92, 1.055 * a ** (1 / 2.4) - 0.055), 0, 1)
    return Image.fromarray((a * 255 + 0.5).astype("uint8"))


os.makedirs(OUT, exist_ok=True)
for shape, columns in COLUMNS.items():
    def source(name):
        return os.path.join(sys.argv[1], f"{shape}_{name}.png")

    def save(im, name, quality):
        path = os.path.join(OUT, f"{shape}_{name}.webp")
        im.save(path, quality=quality, method=6)
        print(os.path.basename(path), im.size, os.path.getsize(path) // 1024, "KB")
    if not os.path.exists(source("all")):
        continue
    save(brighter(Image.open(source("base")).convert("RGB"), LIFT), "dark", 90)
    save(Image.open(source("all")).convert("RGB"), "full", 82)
    save(Image.open(source("ticks")).convert("L").convert("RGB"), "ticks", 60)
    lights = [Image.open(f).convert("RGB") for f in sorted(glob.glob(source("light_*")))]
    # These only say where light falls, so small is plenty
    w, h = lights[0].size
    shrink = max(1, round(max(w, h) / 480))
    w, h = w // shrink, h // shrink
    sheet = Image.new("RGB", (w * columns, h * (len(lights) // columns)))
    for i, im in enumerate(lights):
        sheet.paste(im.resize((w, h), Image.LANCZOS), (i % columns * w, i // columns * h))
    save(sheet, "lights", 74)
